"""Download Dukascopy h1 or m15 BID/ASK candles into the walk-forward CSV schema."""

import argparse
import csv
import math
import subprocess
import tempfile
import warnings
from datetime import date
from pathlib import Path


INSTRUMENTS = {
    'EUR/USD': 'eurusd',
    'S&P500': 'usa500idxusd',
    'DAX': 'deuidxeur',
    'GOLD': 'xauusd',
    'BITCOIN': 'btcusd',
    'ETHEREUM': 'ethusd',
}
CLI_PACKAGE = 'dukascopy-node@1.52.0'
CSV_FIELDS = ['timestamp', 'bid_open', 'bid_high', 'bid_low', 'bid_close',
              'ask_open', 'ask_high', 'ask_low', 'ask_close']


def instrument_for_market(market):
    try:
        return INSTRUMENTS[market]
    except KeyError as exc:
        raise ValueError(f'No Dukascopy instrument configured for {market!r}') from exc


def _timestamp_seconds(value):
    stamp = float(value)
    return stamp / 1000.0 if abs(stamp) >= 1e11 else stamp


def merge_bid_ask_candles(bid_rows, ask_rows, *, allow_partial=False, drop_invalid_quotes=False):
    """Join BID/ASK candles by UTC time; optionally drop and report unmatched bars."""
    bid_by_ts = {_timestamp_seconds(row['timestamp']): row for row in bid_rows}
    ask_by_ts = {_timestamp_seconds(row['timestamp']): row for row in ask_rows}
    if not bid_by_ts or not ask_by_ts:
        raise ValueError('Dukascopy returned an empty BID or ASK dataset')
    if bid_by_ts.keys() != ask_by_ts.keys():
        if not allow_partial:
            raise ValueError('BID and ASK candles must have matching timestamps')
        bid_only = bid_by_ts.keys() - ask_by_ts.keys()
        ask_only = ask_by_ts.keys() - bid_by_ts.keys()
        warnings.warn(
            f'Dukascopy BID/ASK timestamp mismatch: dropped unmatched BID={len(bid_only)}, '
            f'ASK={len(ask_only)} candles; retaining only exact UTC matches.',
            RuntimeWarning, stacklevel=2,
        )
    common_timestamps = bid_by_ts.keys() & ask_by_ts.keys()
    if not common_timestamps:
        raise ValueError('Dukascopy BID and ASK datasets have no matching timestamps')

    merged = []
    dropped_crossed = []
    for ts in sorted(common_timestamps):
        bid, ask = bid_by_ts[ts], ask_by_ts[ts]
        crossed_fields = []
        for field in ('open', 'high', 'low', 'close'):
            bid_price, ask_price = float(bid[field]), float(ask[field])
            if math.isfinite(bid_price) and math.isfinite(ask_price) and bid_price > 0 and ask_price < bid_price:
                crossed_fields.append(field)
        if crossed_fields:
            if drop_invalid_quotes:
                dropped_crossed.append((ts, crossed_fields))
                continue
            raise ValueError(f'Invalid Dukascopy crossed quote: ask < bid ({", ".join(crossed_fields)}, {ts})')
        bar = {'timestamp': ts}
        for field in ('open', 'high', 'low', 'close'):
            bid_price = float(bid[field])
            ask_price = float(ask[field])
            if not (math.isfinite(bid_price) and math.isfinite(ask_price)
                    and bid_price > 0 and ask_price > 0):
                raise ValueError(f'Invalid Dukascopy quote price ({field}, {ts})')
            bar[f'bid_{field}'] = bid_price
            bar[f'ask_{field}'] = ask_price
        if bid.get('volume') not in (None, ''):
            volume = float(bid['volume'])
            if not math.isfinite(volume) or volume < 0:
                raise ValueError(f'Invalid BID volume at {ts}')
            bar['volume'] = volume
        for side in ('bid', 'ask'):
            if (bar[f'{side}_high'] < max(bar[f'{side}_open'], bar[f'{side}_close'], bar[f'{side}_low'])
                    or bar[f'{side}_low'] > min(bar[f'{side}_open'], bar[f'{side}_close'], bar[f'{side}_high'])):
                raise ValueError(f'Invalid {side.upper()} OHLC range at {ts}')
        merged.append(bar)
    if dropped_crossed:
        warnings.warn(
            f'Dukascopy contained {len(dropped_crossed)} crossed BID/ASK candles; dropped invalid timestamps.',
            RuntimeWarning, stacklevel=2,
        )
    if not merged:
        raise ValueError('No valid BID/ASK quote bars remain after filtering')
    return merged


def _read_candles(path):
    with Path(path).open('r', newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        required = {'timestamp', 'open', 'high', 'low', 'close'}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f'Unexpected Dukascopy CSV format in {path}')
        return list(reader)


def _download_side(instrument, start, end, side, directory, timeframe='h1'):
    output = Path(directory) / f'{side}.csv'
    command = [
        'npx', '--yes', f'--package={CLI_PACKAGE}', '--', 'dukascopy-node',
        '-i', instrument, '-from', start, '-to', end,
        '-t', timeframe, '-p', side, '-v', '-f', 'csv', '-dir', str(directory),
        '-fn', side, '--retries', '3', '--no-fail-after-retries',
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or 'no CLI output').strip()
        raise RuntimeError(f'Dukascopy {side.upper()} download failed: {detail[-1500:]}')
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f'Dukascopy CLI did not create expected file: {output}')
    return _read_candles(output)


def download_market(market, start, end, output_dir, *, timeframe="h1"):
    """Download BID/ASK candles at h1 or m15 resolution."""
    # ISO dates are intentionally strict: the CLI interprets date boundaries in UTC.
    start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
    if end_date <= start_date:
        raise ValueError('End date must be later than start date')
    if timeframe not in ('h1', 'm15'):
        raise ValueError('timeframe must be h1 or m15')
    instrument = instrument_for_market(market)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = ''.join(c if c.isalnum() else '_' for c in market).strip('_') + '.csv'

    with tempfile.TemporaryDirectory(prefix='dukascopy_') as temp_dir:
        bid_rows = _download_side(instrument, start, end, 'bid', temp_dir, timeframe)
        ask_rows = _download_side(instrument, start, end, 'ask', temp_dir, timeframe)
    bars = merge_bid_ask_candles(bid_rows, ask_rows, allow_partial=True, drop_invalid_quotes=True)

    target = output_dir / filename
    fields = CSV_FIELDS + (['volume'] if any('volume' in bar for bar in bars) else [])
    with target.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows({key: bar.get(key, '') for key in fields} for bar in bars)
    return target, len(bars), instrument


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--markets', nargs='+', choices=sorted(INSTRUMENTS), default=list(INSTRUMENTS))
    parser.add_argument('--from', dest='start', required=True, help='Start date, UTC, YYYY-MM-DD')
    parser.add_argument('--to', dest='end', required=True, help='Exclusive end date, UTC, YYYY-MM-DD')
    parser.add_argument('--output-dir', default='data/dukascopy')
    parser.add_argument('--timeframe', choices=('h1', 'm15'), default='h1')
    args = parser.parse_args()

    failures = 0
    for market in args.markets:
        try:
            path, count, instrument = download_market(market, args.start, args.end, args.output_dir, timeframe=args.timeframe)
            print(f'{market}: {count} {args.timeframe} BID/ASK bars from {instrument} -> {path}')
        except Exception as exc:
            failures += 1
            print(f'{market}: ERROR: {exc}')
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
