"""Download Dukascopy hourly BID/ASK candles into the walk-forward CSV schema."""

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


def merge_bid_ask_candles(bid_rows, ask_rows, *, allow_partial=False):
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
    for ts in sorted(common_timestamps):
        bid, ask = bid_by_ts[ts], ask_by_ts[ts]
        bar = {'timestamp': ts}
        for field in ('open', 'high', 'low', 'close'):
            bid_price = float(bid[field])
            ask_price = float(ask[field])
            if not (math.isfinite(bid_price) and math.isfinite(ask_price)
                    and bid_price > 0 and ask_price >= bid_price):
                raise ValueError(f'Invalid Dukascopy quote: ask must be >= bid ({field}, {ts})')
            bar[f'bid_{field}'] = bid_price
            bar[f'ask_{field}'] = ask_price
        for side in ('bid', 'ask'):
            if (bar[f'{side}_high'] < max(bar[f'{side}_open'], bar[f'{side}_close'], bar[f'{side}_low'])
                    or bar[f'{side}_low'] > min(bar[f'{side}_open'], bar[f'{side}_close'], bar[f'{side}_high'])):
                raise ValueError(f'Invalid {side.upper()} OHLC range at {ts}')
        merged.append(bar)
    return merged


def _read_candles(path):
    with Path(path).open('r', newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        required = {'timestamp', 'open', 'high', 'low', 'close'}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f'Unexpected Dukascopy CSV format in {path}')
        return list(reader)


def _download_side(instrument, start, end, side, directory):
    output = Path(directory) / f'{side}.csv'
    command = [
        'npx', '--yes', f'--package={CLI_PACKAGE}', '--', 'dukascopy-node',
        '-i', instrument, '-from', start, '-to', end,
        '-t', 'h1', '-p', side, '-f', 'csv', '-dir', str(directory),
        '-fn', side, '--retries', '3', '--retry-on-empty',
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or 'no CLI output').strip()
        raise RuntimeError(f'Dukascopy {side.upper()} download failed: {detail[-1500:]}')
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f'Dukascopy CLI did not create expected file: {output}')
    return _read_candles(output)


def download_market(market, start, end, output_dir):
    """Download hourly BID and ASK candles and write the existing importer CSV."""
    # ISO dates are intentionally strict: the CLI interprets date boundaries in UTC.
    start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
    if end_date <= start_date:
        raise ValueError('End date must be later than start date')
    instrument = instrument_for_market(market)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = ''.join(c if c.isalnum() else '_' for c in market).strip('_') + '.csv'

    with tempfile.TemporaryDirectory(prefix='dukascopy_') as temp_dir:
        bid_rows = _download_side(instrument, start, end, 'bid', temp_dir)
        ask_rows = _download_side(instrument, start, end, 'ask', temp_dir)
    bars = merge_bid_ask_candles(bid_rows, ask_rows, allow_partial=True)

    target = output_dir / filename
    with target.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows({key: bar[key] for key in CSV_FIELDS} for bar in bars)
    return target, len(bars), instrument


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--markets', nargs='+', choices=sorted(INSTRUMENTS), default=list(INSTRUMENTS))
    parser.add_argument('--from', dest='start', required=True, help='Start date, UTC, YYYY-MM-DD')
    parser.add_argument('--to', dest='end', required=True, help='Exclusive end date, UTC, YYYY-MM-DD')
    parser.add_argument('--output-dir', default='data/dukascopy')
    args = parser.parse_args()

    failures = 0
    for market in args.markets:
        try:
            path, count, instrument = download_market(market, args.start, args.end, args.output_dir)
            print(f'{market}: {count} hourly BID/ASK bars from {instrument} -> {path}')
        except Exception as exc:
            failures += 1
            print(f'{market}: ERROR: {exc}')
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
