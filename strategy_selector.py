"""Conservative per-instrument strategy selector; defaults to NO_STRATEGY."""
from __future__ import annotations

import math


def select_strategy_for_instrument(instrument, candidate_metrics, *, min_trades=30,
                                   min_folds=3, min_positive_fold_ratio=0.60,
                                   max_drawdown_r=20.0, confidence_z=1.96,
                                   require_complete_costs=True):
    if not isinstance(instrument, str) or not instrument.strip():
        raise ValueError('instrument is required')
    if not isinstance(candidate_metrics, dict):
        raise TypeError('candidate_metrics must be a mapping')
    rejected, eligible = {}, []
    for strategy_id, metrics in candidate_metrics.items():
        reasons = []
        n = int(metrics.get('n_trades', 0))
        folds = int(metrics.get('folds_with_trades', metrics.get('folds_evaluated', 0)))
        positives = int(metrics.get('positive_folds', 0))
        expectancy = float(metrics.get('expectancy_r', 0.0))
        std = float(metrics.get('fold_expectancy_std_r', metrics.get('expectancy_std_r', 0.0)))
        drawdown = float(metrics.get('max_drawdown_r', math.inf))
        costs_complete = bool(metrics.get('costs_complete', False))
        if n < min_trades:
            reasons.append('insufficient_trades')
        if folds < min_folds:
            reasons.append('insufficient_fold_coverage')
        if folds and positives / folds < min_positive_fold_ratio:
            reasons.append('unstable_fold_results')
        if not math.isfinite(expectancy) or not math.isfinite(std) or std < 0:
            reasons.append('invalid_expectancy_statistics')
            lower_bound = -math.inf
        else:
            lower_bound = expectancy - confidence_z * std / math.sqrt(max(1, folds))
            if lower_bound <= 0:
                reasons.append('non_positive_expectancy_lower_bound')
        if not math.isfinite(drawdown) or drawdown > max_drawdown_r:
            reasons.append('drawdown_limit_exceeded')
        if require_complete_costs and not costs_complete:
            reasons.append('incomplete_costs')
        if reasons:
            rejected[strategy_id] = reasons
        else:
            eligible.append((lower_bound, expectancy, -drawdown, strategy_id))
    if not eligible:
        return {
            'instrument': instrument, 'decision': 'NO_STRATEGY',
            'selected_strategy_id': None, 'rejected_candidates': rejected,
            'selection_policy': {
                'min_trades': min_trades, 'min_folds': min_folds,
                'min_positive_fold_ratio': min_positive_fold_ratio,
                'max_drawdown_r': max_drawdown_r, 'confidence_z': confidence_z,
                'require_complete_costs': require_complete_costs,
            },
        }
    eligible.sort(reverse=True)
    best = eligible[0]
    return {
        'instrument': instrument, 'decision': 'SELECTED',
        'selected_strategy_id': best[3], 'conservative_expectancy_lower_bound_r': best[0],
        'rejected_candidates': rejected,
        'selection_policy': {
            'min_trades': min_trades, 'min_folds': min_folds,
            'min_positive_fold_ratio': min_positive_fold_ratio,
            'max_drawdown_r': max_drawdown_r, 'confidence_z': confidence_z,
            'require_complete_costs': require_complete_costs,
        },
    }
