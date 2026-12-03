"""Leakage-aware, hourly OHLCV walk-forward comparison: fixed vs learned scoring.

This research harness deliberately uses a single common timeframe (60m) across
assets because intraday history retention differs by provider. It does not
mutate production FeatureWeights or live/shadow state.
"""
import argparse
from bisect import bisect_right
import csv
import json
import math
from pathlib import Path

import agent as tb
from backtest_engine import chronological_walk_forward_splits, align_timeframes_at

DEFAULT_MARKETS = ['EUR/USD', 'S&P500', 'DAX', 'GOLD', 'BITCOIN', 'ETHEREUM']
DEFAULT_THRESHOLDS = [0.52, 0.55, 0.58, 0.62, 0.66]


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def _sigmoid(value):
    value = max(-30.0, min(30.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def resample_timeframe(bars, hours):
    """UTC epoch-anchored OHLCV bars; available_at is the bucket close."""
    seconds = int(hours) * 3600
    buckets = {}
    for bar in sorted(bars, key=lambda x: float(x['timestamp'])):
        ts = int(float(bar['timestamp']))
        start = (ts // (86400 if hours == 24 else seconds)) * (86400 if hours == 24 else seconds)
        buckets.setdefault(start, []).append(bar)
    result = []
    for start, group in sorted(buckets.items()):
        if hours != 24 and len(group) != hours:
            continue
        available_at = int(float(group[-1]['timestamp'])) + 3600 if hours == 24 else start + seconds
        result.append({'timestamp': start, 'available_at': available_at,
            'open': float(group[0]['open']), 'high': max(float(x['high']) for x in group),
            'low': min(float(x['low']) for x in group), 'close': float(group[-1]['close']),
            'volume': sum(float(x.get('volume', 0) or 0) for x in group)})
    return result


def add_mtf_features(rows, bars):
    """Attach prior completed 4h/1d close-to-close trends as-of each hourly close."""
    frames = {'4h': resample_timeframe(bars, 4), '1d': resample_timeframe(bars, 24)}
    availability = {name: [float(item['available_at']) for item in frame]
                    for name, frame in frames.items()}
    for row in rows:
        decision_at = float(bars[row['index']]['timestamp']) + 3600
        for name, frame in frames.items():
            idx = bisect_right(availability[name], decision_at) - 1
            if idx <= 0:
                row['features'][f'{name}_trend'] = 0.0
            else:
                row['features'][f'{name}_trend'] = (
                    1.0 if float(frame[idx]['close']) >= float(frame[idx-1]['close']) else -1.0)
    return rows

def resolve_cost_profile(market, profiles=None, fallback_bps=4.0):
    """spread_bps is full spread; commission/slippage are per side."""
    profile = (profiles or {}).get(market)
    if not profile:
        return {'round_trip_bps': float(fallback_bps), 'is_instrument_specific': False,
                'components_bps': {'fallback': float(fallback_bps)}}
    components = {'spread': float(profile.get('spread_bps', 0.0)),
        'commission': 2.0 * float(profile.get('commission_bps', 0.0)),
        'slippage': 2.0 * float(profile.get('slippage_bps', 0.0)),
        'financing': float(profile.get('financing_bps', 0.0))}
    if any(v < 0 or not math.isfinite(v) for v in components.values()):
        raise ValueError(f'Invalid transaction cost profile for {market}')
    return {'round_trip_bps': sum(components.values()), 'is_instrument_specific': True,
            'components_bps': components}


def aggregate_fold_metrics(folds):
    return _metrics([float(v) for fold in folds for v in fold.get('trade_returns_r', [])])


def build_feature_rows(bars, lookback=50, horizon=24, use_mtf=True):
    """Features at i use bars <=i; label uses close[i+horizon]."""
    rows = []
    closes = [float(b['close']) for b in bars]
    for i in range(lookback, len(bars) - horizon):
        recent = closes[i-lookback+1:i+1]
        sma20 = _mean(recent[-20:])
        sma50 = _mean(recent)
        changes = [recent[j] - recent[j-1] for j in range(1, len(recent))]
        gains = [max(0.0, x) for x in changes[-14:]]
        losses = [max(0.0, -x) for x in changes[-14:]]
        avg_gain, avg_loss = _mean(gains), _mean(losses)
        rsi = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
        price = closes[i]
        features = {
            'trend20': 1.0 if price >= sma20 else -1.0,
            'trend50': 1.0 if price >= sma50 else -1.0,
            'momentum': max(-1.0, min(1.0, (rsi - 50.0) / 25.0)),
            'return5': max(-1.0, min(1.0, (price / closes[i-5] - 1.0) * 20.0)),
        }
        true_ranges = []
        for j in range(i-13, i+1):
            previous_close = closes[j-1] if j > 0 else closes[j]
            true_ranges.append(max(float(bars[j]['high'])-float(bars[j]['low']),
                                   abs(float(bars[j]['high'])-previous_close),
                                   abs(float(bars[j]['low'])-previous_close)))
        atr = _mean(true_ranges)
        future_return = closes[i+horizon] / price - 1.0
        rows.append({'index': i, 'features': features, 'label': int(future_return > 0),
                     'future_return': future_return, 'atr': atr})
    return rows


class LogisticModel:
    """Small deterministic standardized logistic SGD model for research only."""
    def __init__(self, weights=None, bias=0.0, means=None, scales=None):
        self.weights = weights or {}
        self.bias = float(bias)
        self.means = means or {}
        self.scales = scales or {}

    @classmethod
    def fit(cls, rows, epochs=30, learning_rate=0.08, l2=0.002):
        if len(rows) < 20:
            raise ValueError('at least 20 labeled training rows are required')
        names = sorted(rows[0]['features'])
        means = {k: _mean([r['features'][k] for r in rows]) for k in names}
        scales = {k: max(1e-8, math.sqrt(_mean([(r['features'][k]-means[k])**2 for r in rows]))) for k in names}
        weights, bias = {k: 0.0 for k in names}, 0.0
        for _ in range(epochs):
            for row in rows:
                x = {k: (row['features'][k]-means[k])/scales[k] for k in names}
                p = _sigmoid(bias + sum(weights[k]*x[k] for k in names))
                error = p - row['label']
                for k in names:
                    weights[k] -= learning_rate * (error*x[k] + l2*weights[k])
                bias -= learning_rate * error
        return cls(weights, bias, means, scales)

    def predict(self, features):
        x = {k: (features[k]-self.means[k])/self.scales[k] for k in self.weights}
        return _sigmoid(self.bias + sum(self.weights[k]*x[k] for k in self.weights))


def _baseline_probability(features):
    raw = 0.35*features['trend20'] + 0.30*features['trend50'] + 0.20*features['momentum'] + 0.15*features['return5']
    return _sigmoid(2.0 * raw)


def _metrics(values):
    wins = sum(x for x in values if x > 0)
    losses = -sum(x for x in values if x < 0)
    equity = peak = max_dd = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_dd = max(max_dd, peak-equity)
    mean = _mean(values)
    std = math.sqrt(_mean([(x-mean)**2 for x in values])) if values else 0.0
    return {'n_trades': len(values), 'win_rate': sum(x > 0 for x in values)/len(values) if values else 0.0,
            'expectancy_r': mean, 'profit_factor': wins/losses if losses else (None if wins else 0.0),
            'total_r': sum(values), 'max_drawdown_r': max_dd,
            'sharpe_per_trade': mean/std*math.sqrt(len(values)) if std and values else 0.0}


def _evaluate(rows, bars, model, threshold, horizon, cost_bps, boundary_index=None):
    values, last_exit = [], -1
    for row in rows:
        i = row['index']
        if i <= last_exit or i+1+horizon >= len(bars) or (boundary_index is not None and i+1+horizon >= boundary_index):
            continue
        p_up = model.predict(row['features']) if model else _baseline_probability(row['features'])
        confidence = max(p_up, 1.0-p_up)
        if confidence < threshold:
            continue
        direction = 1.0 if p_up >= 0.5 else -1.0
        entry = float(bars[i+1]['open'])
        exit_price = float(bars[i+1+horizon]['close'])
        risk = max(1e-9, float(row['atr']) * 1.5, abs(entry) * 1e-6)
        gross_r = direction * (exit_price-entry) / risk
        costs = (cost_bps / 10000.0) * entry / risk
        values.append(gross_r-costs)
        last_exit = i+horizon
    metrics = _metrics(values)
    metrics['trade_returns_r'] = values
    return metrics


def compare_strategies(bars, *, train_size=1500, validation_size=250, test_size=250,
                       step=1000, lookback=50, horizon=24, min_validation_trades=5,
                       cost_bps=4.0, embargo_bars=None):
    rows = build_feature_rows(bars, lookback, horizon)
    if embargo_bars is None:
        embargo_bars = horizon
    splits = chronological_walk_forward_splits(len(rows), train_size=train_size,
        validation_size=validation_size, test_size=test_size, step=step)
    fold_results = {'baseline': [], 'adaptive': []}
    for train, validation, test in splits:
        train_rows = rows[train.start:max(train.start, train.stop-embargo_bars)]
        val_rows = rows[validation.start+embargo_bars:validation.stop-embargo_bars]
        test_rows = rows[test.start+embargo_bars:test.stop]
        val_boundary = rows[validation.stop-embargo_bars-1]['index'] if validation.stop-embargo_bars > validation.start+embargo_bars else None
        test_boundary = rows[test.stop-1]['index'] if test.stop > test.start else None
        if len(train_rows) < 20 or not val_rows or not test_rows:
            continue
        model = LogisticModel.fit(train_rows)
        for name, candidate in [('baseline', None), ('adaptive', model)]:
            choices = []
            for threshold in DEFAULT_THRESHOLDS:
                metrics = _evaluate(val_rows, bars, candidate, threshold, horizon, cost_bps, val_boundary)
                if metrics['n_trades'] >= min_validation_trades:
                    choices.append((metrics['expectancy_r'], threshold))
            if not choices:
                continue
            _, selected = max(choices, key=lambda x: (x[0], -x[1]))
            tested = _evaluate(test_rows, bars, candidate, selected, horizon, cost_bps, test_boundary)
            fold_results[name].append({'threshold': selected, **tested})
    summary = {}
    for name, folds in fold_results.items():
        pooled = aggregate_fold_metrics(folds)
        summary[name] = {**pooled, 'folds': len(folds), 'fold_details': folds}
    return {'folds': len(splits), 'baseline': summary['baseline'], 'adaptive': summary['adaptive']}


def fetch_market_bars(market, interval='60m', period='2y'):
    info = tb.MARKETS.get(market)
    if not info:
        raise ValueError(f'Unsupported market: {market}')
    data, source = tb.get_price_data(market, info['symbol'], interval, period)
    if not data:
        raise RuntimeError(f'No historical data for {market} ({interval}/{period})')
    keys = ('opens', 'highs', 'lows', 'prices', 'volumes', 'timestamps')
    if any(len(data.get(key, [])) == 0 for key in keys):
        raise RuntimeError(f'Incomplete OHLCV data for {market}')
    n = min(len(data[k]) for k in keys)
    bars = [{'open': data['opens'][i], 'high': data['highs'][i], 'low': data['lows'][i],
             'close': data['prices'][i], 'volume': data['volumes'][i],
             'timestamp': data['timestamps'][i]} for i in range(n)]
    bars.sort(key=lambda x: x['timestamp'])
    deduped = []
    seen = set()
    for bar in bars:
        ts = bar['timestamp']
        if ts not in seen:
            deduped.append(bar); seen.add(ts)
    return deduped, source


def run_universe(markets=DEFAULT_MARKETS, *, interval='60m', period='2y',
                 train_size=1500, validation_size=250, test_size=250,
                 step=1000, lookback=50, horizon=24, cost_bps=4.0,
                 min_validation_trades=5, output_dir='walk_forward_reports', cost_profiles=None):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows_out = []
    for market in markets:
        try:
            bars, source = fetch_market_bars(market, interval, period)
            cost_profile = resolve_cost_profile(market, cost_profiles, cost_bps)
            result = compare_strategies(bars, train_size=train_size,
                validation_size=validation_size, test_size=test_size, step=step,
                lookback=lookback, horizon=horizon, cost_bps=cost_profile['round_trip_bps'],
                min_validation_trades=min_validation_trades)
            rows_out.append({'market': market, 'source': source, 'bars': len(bars), 'cost_profile': cost_profile,
                'baseline': result['baseline'], 'adaptive': result['adaptive'], 'error': None})
        except Exception as exc:
            rows_out.append({'market': market, 'source': None, 'bars': 0, 'cost_profile': None,
                'baseline': {}, 'adaptive': {}, 'error': str(exc)})
    serializable = json.loads(json.dumps(rows_out, allow_nan=False, default=str))
    (output/'summary.json').write_text(json.dumps(serializable, indent=2, ensure_ascii=False), encoding='utf-8')
    with (output/'summary.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=['market','source','bars','baseline_trades','baseline_expectancy_r',
            'baseline_win_rate','baseline_total_r','adaptive_trades','adaptive_expectancy_r',
            'adaptive_win_rate','adaptive_total_r','cost_round_trip_bps','cost_is_instrument_specific','error'])
        writer.writeheader()
        for item in rows_out:
            b, a = item['baseline'], item['adaptive']
            writer.writerow({'market': item['market'], 'source': item['source'], 'bars': item['bars'],
                'baseline_trades': b.get('n_trades'), 'baseline_expectancy_r': b.get('expectancy_r'),
                'baseline_win_rate': b.get('win_rate'), 'baseline_total_r': b.get('total_r'),
                'adaptive_trades': a.get('n_trades'), 'adaptive_expectancy_r': a.get('expectancy_r'),
                'adaptive_win_rate': a.get('win_rate'), 'adaptive_total_r': a.get('total_r'),
                'cost_round_trip_bps': (item.get('cost_profile') or {}).get('round_trip_bps'),
                'cost_is_instrument_specific': (item.get('cost_profile') or {}).get('is_instrument_specific'), 'error': item['error']})
    return rows_out


def main():
    parser = argparse.ArgumentParser(description='Real-data walk-forward: fixed vs adaptive scoring')
    parser.add_argument('--markets', nargs='+', default=DEFAULT_MARKETS)
    parser.add_argument('--interval', default='60m', choices=['60m'])
    parser.add_argument('--period', default='2y')
    parser.add_argument('--train-size', type=int, default=1500)
    parser.add_argument('--validation-size', type=int, default=250)
    parser.add_argument('--test-size', type=int, default=250)
    parser.add_argument('--step', type=int, default=1000)
    parser.add_argument('--lookback', type=int, default=50)
    parser.add_argument('--horizon', type=int, default=24)
    parser.add_argument('--cost-bps', type=float, default=4.0, help='fallback round-trip transaction cost in bps')
    parser.add_argument('--cost-profiles', help='JSON map: market -> spread_bps, commission_bps, slippage_bps, financing_bps')
    parser.add_argument('--min-validation-trades', type=int, default=5)
    parser.add_argument('--output-dir', default='walk_forward_reports')
    args = parser.parse_args()
    if args.cost_bps < 0:
        parser.error('--cost-bps must be >= 0')
    profiles = json.loads(Path(args.cost_profiles).read_text(encoding='utf-8')) if args.cost_profiles else None
    results = run_universe(args.markets, interval=args.interval, period=args.period,
        train_size=args.train_size, validation_size=args.validation_size,
        test_size=args.test_size, step=args.step, lookback=args.lookback,
        horizon=args.horizon, cost_bps=args.cost_bps,
        min_validation_trades=args.min_validation_trades, output_dir=args.output_dir, cost_profiles=profiles)
    for row in results:
        print(f"{row['market']}: source={row['source']} bars={row['bars']} error={row['error']}")
        if not row['error']:
            for strategy in ('baseline','adaptive'):
                m=row[strategy]
                print(f"  {strategy}: trades={m['n_trades']} expectancy={m['expectancy_r']:.4f}R win={m['win_rate']:.1%} total={m['total_r']:.2f}R")
    print(f"Reports: {args.output_dir}/summary.csv and summary.json")


if __name__ == '__main__':
    main()