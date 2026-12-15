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
from datetime import datetime, timezone
from pathlib import Path

import agent as tb
from support_resistance import analyze_support_resistance, analyze_mtf_support_resistance
from backtest_engine import chronological_walk_forward_splits, align_timeframes_at
from strategies.current import validate_pullback_entry

DEFAULT_MARKETS = ['EUR/USD', 'S&P500', 'DAX', 'GOLD', 'BITCOIN', 'ETHEREUM']
DEFAULT_THRESHOLDS = [0.52, 0.55, 0.58, 0.62, 0.66]
MIN_OOS_TRADES_FOR_EVIDENCE = 30
MIN_OOS_FOLDS_FOR_EVIDENCE = 3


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
        expected = 24 if hours == 24 else hours
        stamps = [int(float(item['timestamp'])) for item in group]
        if len(group) != expected or any(b - a != 3600 for a, b in zip(stamps, stamps[1:])):
            continue
        available_at = start + seconds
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

def resolve_cost_profile(market, profiles=None, fallback_bps=4.0, assumed_cost_profiles=None):
    """Resolve legacy flat costs or a detailed INSTRUMENT_COST_TABLE quote/financing profile.

    INSTRUMENT_COST_TABLE profiles deliberately do not invent variable spread or slippage values.
    They are not convertible to a flat round-trip bps number.
    """
    if assumed_cost_profiles is not None:
        profile = assumed_cost_profiles.get(market)
        if profile is None:
            raise ValueError(f'No INSTRUMENT_COST_TABLE cost profile for {market}')
        financing = profile.get('financing_daily_pct') or {}
        normalized = {
            'broker': 'INSTRUMENT_COST_TABLE', 'spread_type': profile.get('spread_type', 'variable'),
            'spread_bps': profile.get('spread_bps'),
            'commission_bps_per_side': float(profile.get('commission_bps_per_side', 0.0)),
            'slippage_bps_per_side': profile.get('slippage_bps_per_side'),
            'financing_daily_pct': {'long': float(financing['long']), 'short': float(financing['short'])},
        }
        values = [normalized['commission_bps_per_side'], *normalized['financing_daily_pct'].values()]
        if any(not math.isfinite(v) for v in values) or normalized['commission_bps_per_side'] < 0:
            raise ValueError(f'Invalid INSTRUMENT_COST_TABLE transaction cost profile for {market}')
        if normalized['spread_bps'] is not None and (not math.isfinite(float(normalized['spread_bps'])) or float(normalized['spread_bps']) < 0):
            raise ValueError(f'Invalid INSTRUMENT_COST_TABLE spread for {market}')
        if normalized['slippage_bps_per_side'] is not None and (not math.isfinite(float(normalized['slippage_bps_per_side'])) or float(normalized['slippage_bps_per_side']) < 0):
            raise ValueError(f'Invalid INSTRUMENT_COST_TABLE slippage for {market}')
        normalized['spread_source'] = 'historical_bid_ask_quotes'
        normalized['costs_complete'] = normalized['slippage_bps_per_side'] is not None
        return normalized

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


def calculate_assumed_cost_trade(profile, bars, entry_index, exit_index, risk, direction):
    """Return executable prices and cost in price units; rollover proxy is UTC date change.

    Quote bars must contain bid_open/ask_open and bid_close/ask_close. Slippage
    must be explicitly supplied; a null broker value is never treated as zero.
    UTC date changes are a documented proxy until INSTRUMENT_COST_TABLE broker rollover timestamps
    and triple-swap calendar are ingested. FX conversion is intentionally excluded.
    """
    if profile.get('slippage_bps_per_side') is None:
        raise ValueError('INSTRUMENT_COST_TABLE slippage is unknown; provide an explicit slippage estimate')
    entry_bar, exit_bar = bars[entry_index], bars[exit_index]
    required = ('bid_open', 'ask_open')
    if any(key not in entry_bar for key in required) or 'bid_close' not in exit_bar or 'ask_close' not in exit_bar:
        raise ValueError('INSTRUMENT_COST_TABLE historical bid/ask quotes are required; OHLC mid-price data is insufficient')
    bid_in, ask_in = float(entry_bar['bid_open']), float(entry_bar['ask_open'])
    bid_out, ask_out = float(exit_bar['bid_close']), float(exit_bar['ask_close'])
    if not (0 < bid_in <= ask_in and 0 < bid_out <= ask_out):
        raise ValueError('Invalid INSTRUMENT_COST_TABLE bid/ask quote values')
    entry_exec, exit_exec = (ask_in, bid_out) if direction > 0 else (bid_in, ask_out)
    slippage = float(profile['slippage_bps_per_side']) / 10000.0 * (entry_exec + exit_exec)
    commission = float(profile['commission_bps_per_side']) / 10000.0 * (entry_exec + exit_exec)
    entry_ts = datetime.fromtimestamp(float(entry_bar['timestamp']), timezone.utc).date()
    exit_ts = datetime.fromtimestamp(float(exit_bar['timestamp']), timezone.utc).date()
    rollovers = max(0, (exit_ts - entry_ts).days)
    side = 'long' if direction > 0 else 'short'
    financing_pct = float(profile['financing_daily_pct'][side])
    financing = -entry_exec * rollovers * financing_pct / 100.0
    return {'entry_execution_price': entry_exec, 'exit_execution_price': exit_exec,
            'rollover_count_utc': rollovers, 'financing_cost_price': financing,
            'commission_cost_price': commission, 'slippage_cost_price': slippage,
            'total_cost_r': (commission + slippage + financing) / max(float(risk), 1e-9),
            'rollover_timezone': 'UTC date-boundary proxy', 'currency_conversion_included': False}



def calculate_external_quote_cost(profile, bars, entry_index, exit_index, risk, direction):
    """Use external BID/ASK for execution and snapshot financing, without inventing slippage.

    This is a historical cost-table hybrid: executable prices come from the named external
    quote source, financing/commission come from the INSTRUMENT_COST_TABLE snapshot, and slippage
    plus currency conversion remain excluded and explicitly incomplete.
    """
    entry_bar, exit_bar = bars[entry_index], bars[exit_index]
    required = ('bid_open', 'ask_open')
    if any(key not in entry_bar for key in required) or 'bid_close' not in exit_bar or 'ask_close' not in exit_bar:
        raise ValueError('External BID/ASK quotes are required for proxy execution')
    bid_in, ask_in = float(entry_bar['bid_open']), float(entry_bar['ask_open'])
    bid_out, ask_out = float(exit_bar['bid_close']), float(exit_bar['ask_close'])
    if not (0 < bid_in <= ask_in and 0 < bid_out <= ask_out):
        raise ValueError('Invalid external BID/ASK quote values')
    entry_exec, exit_exec = (ask_in, bid_out) if direction > 0 else (bid_in, ask_out)
    commission = float(profile.get('commission_bps_per_side', 0.0)) / 10000.0 * (entry_exec + exit_exec)
    entry_date = datetime.fromtimestamp(float(entry_bar['timestamp']), timezone.utc).date()
    exit_date = datetime.fromtimestamp(float(exit_bar['timestamp']), timezone.utc).date()
    rollovers = max(0, (exit_date - entry_date).days)
    side = 'long' if direction > 0 else 'short'
    financing_pct = float(profile['financing_daily_pct'][side])
    financing = -entry_exec * rollovers * financing_pct / 100.0
    return {
        'entry_execution_price': entry_exec,
        'exit_execution_price': exit_exec,
        'rollover_count_utc': rollovers,
        'financing_cost_price': financing,
        'commission_cost_price': commission,
        'slippage_cost_price': None,
        'total_cost_r': (commission + financing) / max(float(risk), 1e-9),
        'costs_complete': False,
        'slippage_included': False,
        'currency_conversion_included': False,
        'quote_source': profile.get('spread_source', 'external BID/ASK provider'),
    }


def aggregate_fold_metrics(folds):
    return _metrics([float(v) for fold in folds for v in fold.get('trade_returns_r', [])])


def _support_resistance_features(bars, index, lookback=160):
    """Build S/R features using only completed hourly bars through index."""
    from support_resistance import _atr_from_bars
    history = bars[max(0, index - lookback + 1):index + 1]
    if len(history) < 10:
        return {'sr_support_distance_atr': 10.0, 'sr_resistance_distance_atr': 10.0,
                'sr_support_strength': 0.0, 'sr_resistance_strength': 0.0,
                'sr_support_touches': 0.0, 'sr_resistance_touches': 0.0,
                'sr_behavior': 0.0, 'mtf_alignment': 0.0}
    highs = [float(item['high']) for item in history]
    lows = [float(item['low']) for item in history]
    closes = [float(item['close']) for item in history]
    atr = _atr_from_bars(history)
    sr = analyze_support_resistance(highs, lows, closes, atr, lookback=lookback)
    price = closes[-1]
    support = sr['nearest_support']
    resistance = sr['nearest_resistance']
    support_distance = sr['nearest_support_distance_atr']
    resistance_distance = sr['nearest_resistance_distance_atr']
    # Hourly bars and fully closed 4h/1d aggregates are aligned by explicit
    # availability. No partially formed aggregate is passed to the MTF helper.
    hourly = []
    for item in history:
        timestamp = float(item['timestamp'])
        hourly.append({**item, 'timestamp': timestamp, 'available_at': timestamp + 3600})
    frames = {'1h': hourly, '4h': resample_timeframe(history, 4),
              '1d': resample_timeframe(history, 24)}
    mtf = analyze_mtf_support_resistance(frames,
        float(history[-1]['timestamp']) + 3600, price, lookback=lookback)
    behavior_codes = {'breakout_up': 1.0, 'rejection_support': 0.75,
        'retest_support': 0.5, 'between_zones': 0.0,
        'retest_resistance': -0.5, 'rejection_resistance': -0.75,
        'breakout_down': -1.0}
    return {
        'sr_support_distance_atr': min(10.0, float(support_distance)) / 10.0 if support_distance is not None else 1.0,
        'sr_resistance_distance_atr': min(10.0, float(resistance_distance)) / 10.0 if resistance_distance is not None else 1.0,
        'sr_support_strength': float(support['strength']) / 100.0 if support else 0.0,
        'sr_resistance_strength': float(resistance['strength']) / 100.0 if resistance else 0.0,
        'sr_support_touches': min(10.0, float(support['touch_count'])) / 10.0 if support else 0.0,
        'sr_resistance_touches': min(10.0, float(resistance['touch_count'])) / 10.0 if resistance else 0.0,
        'sr_behavior': behavior_codes.get(sr['price_behavior'], 0.0),
        'mtf_alignment': float(mtf['alignment_score']),
    }


SR_FEATURE_GROUPS = {
    'sr_proximity': ['sr_support_distance_atr', 'sr_resistance_distance_atr'],
    'sr_zone_quality': ['sr_support_strength', 'sr_resistance_strength', 'sr_support_touches', 'sr_resistance_touches'],
    'sr_behavior': ['sr_behavior'],
    'mtf_alignment': ['mtf_alignment'],
}


def build_feature_rows(bars, lookback=50, horizon=24, use_mtf=True, include_sr=False):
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
        if include_sr:
            features.update(_support_resistance_features(bars, i))
        rows.append({'index': i, 'features': features, 'label': int(future_return > 0),
                     'future_return': future_return, 'atr': atr, 'sma20': sma20, 'rsi': rsi})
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


def pullback_entry_gate(row, bars, direction):
    """Historical equivalent of the live pullback/extension entry validation."""
    index = int(row.get('index', -1))
    if index < 1 or index >= len(bars):
        return False
    history = bars[index - 1:index + 1]
    return validate_pullback_entry(
        'LONG' if direction > 0 else 'SHORT', price=float(bars[index]['close']),
        sma20=row.get('sma20'), atr=row.get('atr'), rsi=row.get('rsi'),
        opens=[float(bar['open']) for bar in history],
        closes=[float(bar['close']) for bar in history],
    )


def _evaluate(rows, bars, model, threshold, horizon, cost_bps, boundary_index=None, cost_profile=None, entry_gate=None):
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
        if entry_gate is not None and not entry_gate(row, bars, direction):
            continue
        entry_bar, exit_bar = bars[i+1], bars[i+1+horizon]
        entry = float(entry_bar['open'])
        exit_price = float(exit_bar['close'])
        atr = float(row['atr'])
        # Flat/zero-range bars are present in some broker CFD sessions. A tiny
        # price-relative floor would turn them into absurdly large artificial R.
        if not math.isfinite(atr) or atr <= 0:
            continue
        risk = max(1e-9, atr * 1.5, abs(entry) * 1e-6)
        if cost_profile is not None and cost_profile.get('broker') in ('INSTRUMENT_COST_TABLE', 'EXTERNAL_BID_ASK_PROXY'):
            entry_spread = float(entry_bar['ask_open']) - float(entry_bar['bid_open'])
            if not math.isfinite(entry_spread) or entry_spread < 0 or entry_spread >= risk:
                continue
        if cost_profile is not None and cost_profile.get('broker') == 'INSTRUMENT_COST_TABLE':
            assumed_cost = calculate_assumed_cost_trade(cost_profile, bars, i+1, i+1+horizon, risk, direction)
            gross_r = direction * (assumed_cost['exit_execution_price']-assumed_cost['entry_execution_price']) / risk
            values.append(gross_r-assumed_cost['total_cost_r'])
        elif cost_profile is not None and cost_profile.get('broker') == 'EXTERNAL_BID_ASK_PROXY':
            proxy_cost = calculate_external_quote_cost(cost_profile, bars, i+1, i+1+horizon, risk, direction)
            gross_r = direction * (proxy_cost['exit_execution_price']-proxy_cost['entry_execution_price']) / risk
            values.append(gross_r-proxy_cost['total_cost_r'])
        else:
            gross_r = direction * (exit_price-entry) / risk
            costs = (cost_bps / 10000.0) * entry / risk
            values.append(gross_r-costs)
        last_exit = i+horizon
    metrics = _metrics(values)
    metrics['trade_returns_r'] = values
    return metrics


def compare_strategies(bars, *, train_size=1500, validation_size=250, test_size=250,
                       step=1000, lookback=50, horizon=24, min_validation_trades=5,
                       cost_bps=4.0, embargo_bars=None, include_sr=False, cost_profile=None, thresholds=None):
    thresholds = list(thresholds or DEFAULT_THRESHOLDS)
    rows = build_feature_rows(bars, lookback, horizon, include_sr=include_sr)
    if embargo_bars is None:
        embargo_bars = horizon
    splits = chronological_walk_forward_splits(len(rows), train_size=train_size,
        validation_size=validation_size, test_size=test_size, step=step)
    fold_results = {'baseline': [], 'baseline_new_entry': [], 'adaptive': [], 'adaptive_plus_sr': []}
    for train, validation, test in splits:
        train_rows = rows[train.start:max(train.start, train.stop-embargo_bars)]
        val_rows = rows[validation.start+embargo_bars:validation.stop-embargo_bars]
        test_rows = rows[test.start+embargo_bars:test.stop]
        val_boundary = rows[validation.stop-embargo_bars-1]['index'] if validation.stop-embargo_bars > validation.start+embargo_bars else None
        test_boundary = rows[test.stop-1]['index'] if test.stop > test.start else None
        if len(train_rows) < 20 or not val_rows or not test_rows:
            continue
        model = LogisticModel.fit([{**r, 'features': {k: v for k, v in r['features'].items() if k not in sum(SR_FEATURE_GROUPS.values(), [])}} for r in train_rows])
        augmented_model = LogisticModel.fit(train_rows) if include_sr else None
        candidates = [('baseline', None), ('baseline_new_entry', None), ('adaptive', model)]
        if augmented_model is not None:
            candidates.append(('adaptive_plus_sr', augmented_model))
        for name, candidate in candidates:
            entry_gate = pullback_entry_gate if name == 'baseline_new_entry' else None
            choices = []
            for threshold in thresholds:
                scoring_rows = val_rows
                if name == 'adaptive':
                    scoring_rows = [{**r, 'features': {k: v for k, v in r['features'].items() if k not in sum(SR_FEATURE_GROUPS.values(), [])}} for r in val_rows]
                metrics = _evaluate(scoring_rows, bars, candidate, threshold, horizon, cost_bps, val_boundary, cost_profile, entry_gate)
                if metrics['n_trades'] >= min_validation_trades:
                    choices.append((metrics['expectancy_r'], threshold))
            if not choices:
                continue
            _, selected = max(choices, key=lambda x: (x[0], -x[1]))
            scoring_test_rows = test_rows
            if name == 'adaptive':
                scoring_test_rows = [{**r, 'features': {k: v for k, v in r['features'].items() if k not in sum(SR_FEATURE_GROUPS.values(), [])}} for r in test_rows]
            tested = _evaluate(scoring_test_rows, bars, candidate, selected, horizon, cost_bps, test_boundary, cost_profile, entry_gate)
            fold_results[name].append({'threshold': selected, **tested})
    summary = {}
    for name, folds in fold_results.items():
        pooled = aggregate_fold_metrics(folds)
        summary[name] = {**pooled, 'folds': len(folds),
            'sample_adequate': (pooled['n_trades'] >= MIN_OOS_TRADES_FOR_EVIDENCE
                                and len(folds) >= MIN_OOS_FOLDS_FOR_EVIDENCE),
            'fold_details': folds}
    result = {'folds': len(splits), 'baseline': summary['baseline'], 'baseline_new_entry': summary['baseline_new_entry'], 'adaptive': summary['adaptive']}
    if include_sr:
        result['adaptive_plus_sr'] = summary['adaptive_plus_sr']
        result['sr_ablation'] = {}
        for group, names in SR_FEATURE_GROUPS.items():
            ablated_rows = [{**row, 'features': {k: v for k, v in row['features'].items()
                if k not in sum((values for key, values in SR_FEATURE_GROUPS.items() if key != group), [])}}
                for row in rows]
            ablated_folds = []
            for train, validation, test in splits:
                train_rows = ablated_rows[train.start:max(train.start, train.stop-embargo_bars)]
                val_rows = ablated_rows[validation.start+embargo_bars:validation.stop-embargo_bars]
                test_rows = ablated_rows[test.start+embargo_bars:test.stop]
                if len(train_rows) < 20 or not val_rows or not test_rows:
                    continue
                ablated_model = LogisticModel.fit(train_rows)
                choices = []
                val_boundary = rows[validation.stop-embargo_bars-1]['index'] if validation.stop-embargo_bars > validation.start+embargo_bars else None
                for threshold in thresholds:
                    metrics = _evaluate(val_rows, bars, ablated_model, threshold, horizon, cost_bps, val_boundary, cost_profile)
                    if metrics['n_trades'] >= min_validation_trades:
                        choices.append((metrics['expectancy_r'], threshold))
                if not choices:
                    continue
                _, selected = max(choices, key=lambda x: (x[0], -x[1]))
                test_boundary = rows[test.stop-1]['index'] if test.stop > test.start else None
                tested = _evaluate(test_rows, bars, ablated_model, selected, horizon, cost_bps, test_boundary, cost_profile)
                ablated_folds.append({'threshold': selected, **tested})
            ablated_metrics = aggregate_fold_metrics(ablated_folds)
            result['sr_ablation'][group] = {**ablated_metrics,
                'folds': len(ablated_folds),
                'sample_adequate': (ablated_metrics['n_trades'] >= MIN_OOS_TRADES_FOR_EVIDENCE
                                    and len(ablated_folds) >= MIN_OOS_FOLDS_FOR_EVIDENCE),
                'fold_details': ablated_folds}
    return result



def _parse_quote_timestamp(value):
    text_value = str(value).strip()
    try:
        numeric = float(text_value)
        # Epoch milliseconds are 13 digits; seconds are normally 10 digits.
        return numeric / 1000.0 if abs(numeric) >= 1e11 else numeric
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text_value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError(f'Invalid quote timestamp: {value}') from exc
    if parsed.tzinfo is None:
        raise ValueError('Quote timestamps must include an explicit timezone (for example Z or +01:00)')
    return parsed.astimezone(timezone.utc).timestamp()


def load_bid_ask_csv(path):
    """Load timezone-aware bid/ask OHLC CSV and create midpoint OHLC bars.

    Required columns: timestamp, bid_{open,high,low,close},
    ask_{open,high,low,close}. Volume is optional. No quote side is inferred.
    """
    required = {'timestamp'} | {f'{side}_{field}' for side in ('bid', 'ask')
                                for field in ('open', 'high', 'low', 'close')}
    result, previous_ts = [], None
    with Path(path).open('r', newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f'Bid/ask CSV missing columns: {", ".join(sorted(missing))}')
        for line_number, row in enumerate(reader, start=2):
            ts = _parse_quote_timestamp(row['timestamp'])
            if previous_ts is not None and ts == previous_ts:
                raise ValueError(f'duplicate quote timestamp at CSV line {line_number}')
            if previous_ts is not None and ts < previous_ts:
                raise ValueError(f'Quote timestamps must be strictly increasing (line {line_number})')
            previous_ts = ts
            quote = {}
            for field in ('open', 'high', 'low', 'close'):
                bid, ask = float(row[f'bid_{field}']), float(row[f'ask_{field}'])
                if not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask):
                    raise ValueError(f'Invalid quote: ask must be >= bid and prices positive (line {line_number}, {field})')
                quote[f'bid_{field}'], quote[f'ask_{field}'] = bid, ask
                quote[field] = (bid + ask) / 2.0
            # OHLC shape checks independently on both quote sides.
            for side in ('bid', 'ask'):
                if (quote[f'{side}_high'] < max(quote[f'{side}_open'], quote[f'{side}_close'], quote[f'{side}_low'])
                    or quote[f'{side}_low'] > min(quote[f'{side}_open'], quote[f'{side}_close'], quote[f'{side}_high'])):
                    raise ValueError(f'Invalid {side.upper()} OHLC range at CSV line {line_number}')
            quote['timestamp'] = ts
            quote['volume'] = float(row.get('volume') or 0.0)
            if not math.isfinite(quote['volume']) or quote['volume'] < 0:
                raise ValueError(f'Invalid volume at CSV line {line_number}')
            result.append(quote)
    if not result:
        raise ValueError(f'Bid/ask CSV contains no data rows: {path}')
    return result


def _market_quote_filename(market):
    return ''.join(char if char.isalnum() else '_' for char in market).strip('_') + '.csv'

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
                 min_validation_trades=5, output_dir='walk_forward_reports', cost_profiles=None, assumed_cost_profiles=None, bid_ask_dir=None, bid_ask_source=None, include_sr=True, thresholds=None):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    rows_out = []
    for market in markets:
        try:
            if bid_ask_dir:
                quote_path = Path(bid_ask_dir) / _market_quote_filename(market)
                bars = load_bid_ask_csv(quote_path)
                source = f'external_bid_ask_proxy:{bid_ask_source or quote_path.name}'
            else:
                bars, source = fetch_market_bars(market, interval, period)
            if bid_ask_dir and assumed_cost_profiles is not None:
                table_profile = assumed_cost_profiles.get(market)
                if table_profile is None:
                    raise ValueError(f'No snapshot financing profile for {market}')
                cost_profile = {
                    'broker': 'EXTERNAL_BID_ASK_PROXY',
                    'spread_source': bid_ask_source or 'external BID/ASK provider',
                    'spread_in_execution_prices': True,
                    'commission_bps_per_side': float(table_profile.get('commission_bps_per_side', 0.0)),
                    'financing_daily_pct': table_profile.get('financing_daily_pct') or {},
                    'slippage_bps_per_side': None,
                    'costs_complete': False,
                    'cost_notes': 'External BID/ASK execution proxy + snapshot financing; slippage and FX conversion excluded.',
                }
            else:
                cost_profile = resolve_cost_profile(market, cost_profiles, cost_bps, assumed_cost_profiles)
            if cost_profile.get('broker') == 'INSTRUMENT_COST_TABLE':
                if cost_profile.get('slippage_bps_per_side') is None:
                    raise ValueError('INSTRUMENT_COST_TABLE slippage is unknown; pass --slippage-bps-per-side explicitly')
                quote_fields = ('bid_open', 'ask_open', 'bid_close', 'ask_close')
                if any(any(field not in bar for field in quote_fields) for bar in bars):
                    raise ValueError('cost snapshot mode requires historical bid/ask OHLC; Yahoo OHLC mid-price bars are not sufficient')
            if cost_profile.get('broker') == 'EXTERNAL_BID_ASK_PROXY':
                quote_fields = ('bid_open', 'ask_open', 'bid_close', 'ask_close')
                if any(any(field not in bar for field in quote_fields) for bar in bars):
                    raise ValueError('External BID/ASK proxy mode requires executable quote fields')
            result = compare_strategies(bars, train_size=train_size,
                validation_size=validation_size, test_size=test_size, step=step,
                lookback=lookback, horizon=horizon, cost_bps=cost_profile.get('round_trip_bps', 0.0),
                min_validation_trades=min_validation_trades, include_sr=include_sr,
                cost_profile=cost_profile if cost_profile.get('broker') in ('INSTRUMENT_COST_TABLE', 'EXTERNAL_BID_ASK_PROXY') else None, thresholds=thresholds)
            rows_out.append({'market': market, 'source': source, 'bars': len(bars), 'cost_profile': cost_profile,
                'baseline': result['baseline'], 'baseline_new_entry': result['baseline_new_entry'], 'adaptive': result['adaptive'],
                'adaptive_plus_sr': result.get('adaptive_plus_sr', {}),
                'sr_ablation': result.get('sr_ablation', {}), 'error': None})
        except Exception as exc:
            rows_out.append({'market': market, 'source': None, 'bars': 0, 'cost_profile': None,
                'baseline': {}, 'baseline_new_entry': {}, 'adaptive': {}, 'adaptive_plus_sr': {}, 'sr_ablation': {}, 'error': str(exc)})
    serializable = json.loads(json.dumps(rows_out, allow_nan=False, default=str))
    (output/'summary.json').write_text(json.dumps(serializable, indent=2, ensure_ascii=False), encoding='utf-8')
    with (output/'summary.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=['market','source','bars','baseline_trades','baseline_expectancy_r',
            'baseline_win_rate','baseline_total_r','new_entry_trades','new_entry_expectancy_r','new_entry_win_rate','new_entry_total_r','adaptive_trades','adaptive_expectancy_r',
            'adaptive_win_rate','adaptive_total_r','adaptive_sr_trades','adaptive_sr_expectancy_r',
            'adaptive_sr_total_r','cost_round_trip_bps','cost_is_instrument_specific','cost_model','costs_complete','error'])
        writer.writeheader()
        for item in rows_out:
            b, ne, a = item['baseline'], item.get('baseline_new_entry', {}), item['adaptive']
            writer.writerow({'market': item['market'], 'source': item['source'], 'bars': item['bars'],
                'baseline_trades': b.get('n_trades'), 'baseline_expectancy_r': b.get('expectancy_r'),
                'baseline_win_rate': b.get('win_rate'), 'baseline_total_r': b.get('total_r'),
                'new_entry_trades': ne.get('n_trades'), 'new_entry_expectancy_r': ne.get('expectancy_r'),
                'new_entry_win_rate': ne.get('win_rate'), 'new_entry_total_r': ne.get('total_r'),
                'adaptive_trades': a.get('n_trades'), 'adaptive_expectancy_r': a.get('expectancy_r'),
                'adaptive_win_rate': a.get('win_rate'), 'adaptive_total_r': a.get('total_r'),
                'adaptive_sr_trades': item.get('adaptive_plus_sr', {}).get('n_trades'),
                'adaptive_sr_expectancy_r': item.get('adaptive_plus_sr', {}).get('expectancy_r'),
                'adaptive_sr_total_r': item.get('adaptive_plus_sr', {}).get('total_r'),
                'cost_round_trip_bps': (item.get('cost_profile') or {}).get('round_trip_bps'),
                'cost_is_instrument_specific': (item.get('cost_profile') or {}).get('is_instrument_specific',
                    (item.get('cost_profile') or {}).get('broker') == 'INSTRUMENT_COST_TABLE'),
                'cost_model': (item.get('cost_profile') or {}).get('broker', 'legacy_flat_bps'),
                'costs_complete': (item.get('cost_profile') or {}).get('costs_complete', True), 'error': item['error']})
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
    parser.add_argument('--cost-profiles', help='Legacy JSON map: market -> flat cost components')
    parser.add_argument('--bid-ask-dir', help='Directory with one timezone-aware bid/ask OHLC CSV per market (for example EUR_USD.csv)')
    parser.add_argument('--bid-ask-source', help='Name of the external quote provider; recorded in reports to identify the external quote source')
    parser.add_argument('--cost-snapshot', help='Instrument commission/financing table; with external BID/ASK, slippage remains explicitly excluded')
    parser.add_argument('--slippage-bps-per-side', type=float, help='Explicit slippage assumption per instrument; never inferred from volatility')
    parser.add_argument('--min-validation-trades', type=int, default=5)
    parser.add_argument('--output-dir', default='walk_forward_reports')
    parser.add_argument('--no-sr', action='store_true', help='Skip S/R feature ablation for entry-gate comparisons')
    parser.add_argument('--fixed-threshold', type=float, help='Use one pre-frozen confidence threshold instead of validation tuning')
    args = parser.parse_args()
    if args.cost_bps < 0:
        parser.error('--cost-bps must be >= 0')
    if args.bid_ask_source and not args.bid_ask_dir:
        parser.error('--bid-ask-source requires --bid-ask-dir')
    profiles = json.loads(Path(args.cost_profiles).read_text(encoding='utf-8')) if args.cost_profiles else None
    assumed_cost_profiles = None
    if args.cost_snapshot:
        cost_table_data = json.loads(Path(args.cost_snapshot).read_text(encoding='utf-8'))
        assumed_cost_profiles = {market: {**item, 'slippage_bps_per_side': args.slippage_bps_per_side}
                        for market, item in cost_table_data['instruments'].items()}
    results = run_universe(args.markets, interval=args.interval, period=args.period,
        train_size=args.train_size, validation_size=args.validation_size,
        test_size=args.test_size, step=args.step, lookback=args.lookback,
        horizon=args.horizon, cost_bps=args.cost_bps,
        output_dir=args.output_dir, cost_profiles=profiles,
        assumed_cost_profiles=assumed_cost_profiles, bid_ask_dir=args.bid_ask_dir,
        bid_ask_source=args.bid_ask_source, include_sr=not args.no_sr, thresholds=[args.fixed_threshold] if args.fixed_threshold is not None else None, min_validation_trades=0 if args.fixed_threshold is not None else args.min_validation_trades)
    for row in results:
        print(f"{row['market']}: source={row['source']} bars={row['bars']} error={row['error']}")
        if not row['error']:
            for strategy in ('baseline','baseline_new_entry','adaptive') + (('adaptive_plus_sr',) if row.get('adaptive_plus_sr') else ()):
                m=row[strategy]
                print(f"  {strategy}: trades={m['n_trades']} expectancy={m['expectancy_r']:.4f}R win={m['win_rate']:.1%} total={m['total_r']:.2f}R")
    print(f"Reports: {args.output_dir}/summary.csv and summary.json")


if __name__ == '__main__':
    main()