"""Calibrate adverse execution slippage from broker fills and contemporaneous quotes.

The reference_price must be the executable BID/ASK available when the order was
submitted (ASK for buys, BID for sells), not a candle close or midpoint.
"""
import argparse
import csv
import json
import math
from datetime import datetime
from pathlib import Path

REQUIRED_COLUMNS = {'timestamp', 'instrument', 'side', 'reference_price', 'fill_price', 'order_id'}


def load_execution_fills(path):
    fills = []
    seen_ids = set()
    with open(path, newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f'Missing CSV columns: {", ".join(sorted(missing))}')
        for line, row in enumerate(reader, start=2):
            try:
                timestamp = datetime.fromisoformat(row['timestamp'].strip().replace('Z', '+00:00'))
                if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                    raise ValueError('timestamp must include timezone')
                instrument = row['instrument'].strip().upper()
                side = row['side'].strip().lower()
                reference = float(row['reference_price'])
                fill = float(row['fill_price'])
                order_id = row['order_id'].strip()
                if not instrument or side not in {'buy', 'sell'}:
                    raise ValueError('instrument and side (buy/sell) are required')
                if not math.isfinite(reference) or not math.isfinite(fill) or reference <= 0 or fill <= 0:
                    raise ValueError('prices must be finite and greater than zero')
                if order_id and order_id in seen_ids:
                    raise ValueError(f'duplicate order_id: {order_id}')
                if order_id:
                    seen_ids.add(order_id)
                # Positive = adverse; negative = price improvement.
                adverse_move = fill - reference if side == 'buy' else reference - fill
                fills.append({
                    'timestamp': timestamp.isoformat(), 'instrument': instrument,
                    'side': side, 'reference_price': reference, 'fill_price': fill,
                    'order_id': order_id,
                    'slippage_bps': adverse_move / reference * 10000.0,
                })
            except (TypeError, ValueError) as exc:
                raise ValueError(f'Invalid execution CSV row {line}: {exc}') from exc
    if not fills:
        raise ValueError('No execution fills found')
    return fills


def _percentile(values, percentile):
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def summarize_slippage(fills, min_samples=30):
    if min_samples < 1:
        raise ValueError('min_samples must be at least 1')
    grouped = {}
    for fill in fills:
        grouped.setdefault(fill['instrument'], []).append(float(fill['slippage_bps']))
    instruments = {}
    for instrument, values in sorted(grouped.items()):
        instruments[instrument] = {
            'sample_count': len(values),
            'mean_slippage_bps': sum(values) / len(values),
            'median_slippage_bps': _percentile(values, 50),
            'p95_slippage_bps': _percentile(values, 95),
            'qualified_for_cost_model': len(values) >= min_samples,
            'recommended_bps_per_side': max(0.0, _percentile(values, 95)) if len(values) >= min_samples else None,
        }
    return {
        'methodology': 'Directional fill slippage vs contemporaneous executable quote; positive is adverse.',
        'reference_price_requirement': 'ASK at submission for buys; BID at submission for sells.',
        'minimum_samples_per_instrument': min_samples,
        'instruments': instruments,
        'cost_model_updated': False,
    }


def main():
    parser = argparse.ArgumentParser(description='Calibrate slippage from actual execution fills.')
    parser.add_argument('--input', required=True, help='CSV of broker fills and submission-time executable quotes')
    parser.add_argument('--output', default='slippage_calibration.json')
    parser.add_argument('--min-samples', type=int, default=30)
    args = parser.parse_args()
    result = summarize_slippage(load_execution_fills(args.input), args.min_samples)
    Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
