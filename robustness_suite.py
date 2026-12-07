"""Deterministic robustness diagnostics for research-only strategy evaluation."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
import random
from statistics import mean, median
from zoneinfo import ZoneInfo


def calculate_wfe(in_sample_expectancy: float, out_sample_expectancy: float) -> dict:
    """WFE as OOS/IS expectancy; only meaningful for positive IS expectancy."""
    ins, oos = float(in_sample_expectancy), float(out_sample_expectancy)
    if not (isfinite(ins) and isfinite(oos)):
        raise ValueError('expectancies must be finite')
    eligible = ins > 0
    ratio = oos / ins if eligible else None
    return {'is_expectancy_r': ins, 'oos_expectancy_r': oos,
            'wfe': ratio, 'eligible': eligible,
            'pass': bool(eligible and ratio > 0.50)}


def summarize_wfe(fold_rows) -> dict:
    """Summarize eligible fold WFE ratios without letting tiny IS samples dominate.

    ``median_wfe`` is the descriptive central ratio; ``pass_ratio`` is the
    fraction of eligible folds whose OOS/IS expectancy ratio exceeds 0.50.
    The critic gate should use pass_ratio, not the arithmetic mean of ratios.
    """
    eligible = [float(row['wfe']) for row in fold_rows
                if row.get('eligible') and row.get('wfe') is not None]
    if any(not isfinite(value) for value in eligible):
        raise ValueError('eligible WFE ratios must be finite')
    pass_ratio = sum(value > 0.50 for value in eligible) / len(eligible) if eligible else None
    return {
        'eligible_folds': len(eligible),
        'mean_wfe': mean(eligible) if eligible else None,
        'median_wfe': median(eligible) if eligible else None,
        'pass_ratio': pass_ratio,
        'pass': bool(pass_ratio is not None and pass_ratio > 0.50),
        'threshold': 'WFE > 50% in more than 50% of eligible folds',
    }


def plateau_test(baseline_params: dict, variants: list[dict], *, min_relative_to_best=0.75,
                 min_neighbours=2) -> dict:
    """Check adjacent variants (one numeric parameter step from baseline)."""
    if not isinstance(baseline_params, dict) or not variants:
        raise ValueError('baseline_params and variants are required')
    if not 0 < float(min_relative_to_best) <= 1 or min_neighbours < 1:
        raise ValueError('invalid plateau thresholds')
    normalized = []
    for row in variants:
        params = row.get('params')
        value = float(row.get('expectancy_r'))
        if not isinstance(params, dict) or not isfinite(value):
            raise ValueError('each variant needs params and finite expectancy_r')
        changed = [key for key in baseline_params if params.get(key) != baseline_params[key]]
        if len(changed) == 1:
            key = changed[0]
            try:
                distance = abs(float(params[key]) - float(baseline_params[key]))
            except (TypeError, ValueError):
                continue
            if distance > 0:
                normalized.append({'params': params, 'expectancy_r': value, 'parameter': key})
    baseline = next((float(row['expectancy_r']) for row in variants
                     if row.get('params') == baseline_params), None)
    if baseline is None:
        baseline = max((row['expectancy_r'] for row in variants), default=0.0)
    best = max([baseline] + [row['expectancy_r'] for row in normalized])
    passing = [row for row in normalized if best > 0 and row['expectancy_r'] >= best * min_relative_to_best]
    return {'plateau_pass': best > 0 and len(passing) >= min_neighbours,
            'baseline_expectancy_r': baseline, 'best_expectancy_r': best,
            'neighbour_count': len(normalized), 'stable_neighbour_count': len(passing),
            'min_relative_to_best': min_relative_to_best}


def atr_dynamic_slippage_bps(*, atr: float, price: float, base_bps=0.2,
                             atr_factor=10.0, cap_bps=25.0) -> float:
    """Per-side slippage stress estimate: base + factor * ATR/price in bps."""
    values = [float(atr), float(price), float(base_bps), float(atr_factor), float(cap_bps)]
    if not all(isfinite(value) for value in values) or values[0] < 0 or values[1] <= 0 or min(values[2:]) < 0:
        raise ValueError('ATR, price and slippage parameters must be finite and non-negative; price > 0')
    return min(values[4], values[2] + values[3] * (values[0] / values[1] * 10000.0) / 100.0)


def _drawdown(values):
    equity = peak = 0.0
    worst = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        worst = max(worst, peak - equity)
    return worst


def monte_carlo_stress(trades, *, iterations=1000, seed=17, slippage_multiplier_range=(1.0, 2.0),
                       slippage_base_bps=0.2, atr_slippage_factor=10.0, slippage_cap_bps=25.0) -> dict:
    """Bootstrap trade outcomes and stress per-trade ATR-based execution costs.

    Input can be net-R numbers or dicts with net_r, atr, price and risk_price.
    Dict slippage is deducted twice (entry+exit), in R units.
    """
    if not isinstance(iterations, int) or iterations < 1 or not trades:
        raise ValueError('trades and positive integer iterations are required')
    low, high = map(float, slippage_multiplier_range)
    if not (0 <= low <= high and isfinite(low) and isfinite(high)):
        raise ValueError('invalid slippage multiplier range')
    parsed = []
    for trade in trades:
        if isinstance(trade, dict):
            net = float(trade['net_r'])
            slip_bps = atr_dynamic_slippage_bps(
                atr=trade.get('atr', 0), price=trade['price'], base_bps=slippage_base_bps,
                atr_factor=atr_slippage_factor, cap_bps=slippage_cap_bps,
            )
            risk_price = float(trade.get('risk_price', 0))
            price = float(trade['price'])
            penalty_r = 2 * (slip_bps / 10000) * price / risk_price if risk_price > 0 else 0.0
            parsed.append((net, penalty_r))
        else:
            parsed.append((float(trade), 0.0))
    if any(not isfinite(a) or not isfinite(b) for a, b in parsed):
        raise ValueError('trade returns must be finite')
    rng = random.Random(seed)
    expectancy, drawdowns, totals = [], [], []
    for _ in range(iterations):
        sample = [rng.choice(parsed) for _ in parsed]
        rng.shuffle(sample)
        multiplier = rng.uniform(low, high)
        returns = [net - penalty * multiplier for net, penalty in sample]
        expectancy.append(mean(returns))
        drawdowns.append(_drawdown(returns))
        totals.append(sum(returns))
    expectancy.sort(); drawdowns.sort(); totals.sort()
    q = lambda values, p: values[min(len(values) - 1, int((len(values) - 1) * p))]
    return {'iterations': iterations, 'seed': seed,
            'expectancy_p05_r': q(expectancy, .05), 'expectancy_median_r': q(expectancy, .50),
            'expectancy_p95_r': q(expectancy, .95), 'max_drawdown_p95_r': q(drawdowns, .95),
            'total_r_p05': q(totals, .05), 'probability_negative_total': sum(v < 0 for v in totals) / iterations,
            'dynamic_atr_slippage': True}


def validate_timestamp_integrity(timestamps) -> bool:
    previous = None
    for value in timestamps:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('timestamps must be timezone-aware')
        current = value.astimezone(timezone.utc)
        if previous is not None and current <= previous:
            raise ValueError('timestamps must be strictly increasing in UTC')
        previous = current
    return True


def validate_no_lookahead(data, snapshot_factory, *, indices=None) -> bool:
    """Compare each full-series snapshot with one built from data truncated at i."""
    if not callable(snapshot_factory):
        raise TypeError('snapshot_factory must be callable')
    indices = list(range(len(data))) if indices is None else list(indices)
    for index in indices:
        if index < 0 or index >= len(data):
            raise IndexError('look-ahead check index outside data')
        full = snapshot_factory(index, data)
        truncated = snapshot_factory(index, data[:index + 1])
        if full != truncated:
            raise ValueError(f'look-ahead detected at index {index}')
    return True


def session_window_utc(day, timezone_name, start_hhmm, end_hhmm):
    """Resolve local wall-clock session boundaries to UTC, respecting DST per date."""
    day = date.fromisoformat(day) if isinstance(day, str) else day
    zone = ZoneInfo(timezone_name)
    start = datetime.combine(day, time.fromisoformat(start_hhmm), tzinfo=zone)
    end = datetime.combine(day, time.fromisoformat(end_hhmm), tzinfo=zone)
    if end <= start:
        end += timedelta(days=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def evaluate_strategy_robustness(*, in_sample_trades, out_of_sample_trades,
                                  parameter_variants, monte_carlo_iterations=1000,
                                  monte_carlo_seed=17):
    """Run the standard WFE, plateau and Monte Carlo diagnostics for one candidate."""
    if not in_sample_trades or not out_of_sample_trades:
        raise ValueError('both in-sample and out-of-sample trades are required')
    is_values = [float(row['net_r'] if isinstance(row, dict) else row) for row in in_sample_trades]
    oos_values = [float(row['net_r'] if isinstance(row, dict) else row) for row in out_of_sample_trades]
    wfe = calculate_wfe(mean(is_values), mean(oos_values))
    plateau = plateau_test(parameter_variants['baseline_params'], parameter_variants['variants'])
    monte_carlo = monte_carlo_stress(
        out_of_sample_trades, iterations=monte_carlo_iterations, seed=monte_carlo_seed,
    )
    return {'wfe': wfe, 'plateau': plateau, 'monte_carlo': monte_carlo,
            'data_integrity_required': True,
            'validation_pass': bool(wfe['pass'] and plateau['plateau_pass'])}
