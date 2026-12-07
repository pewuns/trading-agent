"""Conservative per-instrument strategy selector; defaults to NO_STRATEGY."""
from __future__ import annotations

import math


_T95_ONE_SIDED = {
    2: 2.920, 3: 2.353, 4: 2.132, 5: 2.015, 6: 1.943, 7: 1.895,
    8: 1.860, 9: 1.833, 10: 1.812, 11: 1.796, 12: 1.782,
    13: 1.771, 14: 1.761, 15: 1.753, 16: 1.746, 17: 1.740,
    18: 1.734, 19: 1.729, 20: 1.725, 21: 1.721, 22: 1.717,
    23: 1.714, 24: 1.711, 25: 1.708, 26: 1.706, 27: 1.703,
    28: 1.701, 29: 1.699, 30: 1.697,
}

def _confidence_multiplier(folds, override):
    if override is not None:
        value = float(override)
        if not math.isfinite(value) or value < 0:
            raise ValueError('confidence_z override must be finite and non-negative')
        return value
    degrees_freedom = max(1, int(folds) - 1)
    return _T95_ONE_SIDED.get(degrees_freedom, 1.697 if degrees_freedom > 30 else 6.314)


def select_strategy_for_instrument(instrument, candidate_metrics, *, min_trades=30,
                                   min_folds=3, min_positive_fold_ratio=0.60,
                                   max_drawdown_r=20.0, confidence_z=None,
                                   require_complete_costs=False, min_wfe_pass_ratio=None):
    if not isinstance(instrument, str) or not instrument.strip():
        raise ValueError('instrument is required')
    if not isinstance(candidate_metrics, dict):
        raise TypeError('candidate_metrics must be a mapping')
    if min_wfe_pass_ratio is not None:
        min_wfe_pass_ratio = float(min_wfe_pass_ratio)
        if not math.isfinite(min_wfe_pass_ratio) or not 0 <= min_wfe_pass_ratio <= 1:
            raise ValueError('min_wfe_pass_ratio must be between zero and one')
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
        wfe_pass_ratio = metrics.get('wfe_pass_ratio')
        wfe_eligible_folds = int(metrics.get('wfe_eligible_folds', 0))
        if n < min_trades:
            reasons.append('insufficient_trades')
        if folds < min_folds:
            reasons.append('insufficient_fold_coverage')
        if folds and positives / folds < min_positive_fold_ratio:
            reasons.append('unstable_fold_results')
        confidence_multiplier = _confidence_multiplier(folds, confidence_z)
        if not math.isfinite(expectancy) or not math.isfinite(std) or std < 0:
            reasons.append('invalid_expectancy_statistics')
            lower_bound = -math.inf
        else:
            lower_bound = expectancy - confidence_multiplier * std / math.sqrt(max(1, folds))
            if lower_bound <= 0:
                reasons.append('non_positive_expectancy_lower_bound')
        if not math.isfinite(drawdown) or drawdown > max_drawdown_r:
            reasons.append('drawdown_limit_exceeded')
        if min_wfe_pass_ratio is not None:
            if wfe_eligible_folds < min_folds or wfe_pass_ratio is None:
                reasons.append('insufficient_wfe_coverage')
            elif (not math.isfinite(float(wfe_pass_ratio))
                  or not 0 <= float(wfe_pass_ratio) <= 1
                  or float(wfe_pass_ratio) <= min_wfe_pass_ratio):
                reasons.append('wfe_robustness_below_threshold')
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
            'costs_complete': False, 'deployment_eligible': False,
            'selection_policy': {
                'min_trades': min_trades, 'min_folds': min_folds,
                'min_positive_fold_ratio': min_positive_fold_ratio,
                'max_drawdown_r': max_drawdown_r, 'confidence_z_override': confidence_z,
                'confidence_level': 0.95,
                'confidence_method': 'one_sided_student_t_by_fold_count',
                'require_complete_costs': require_complete_costs,
                'min_wfe_pass_ratio': min_wfe_pass_ratio,
            },
        }
    eligible.sort(reverse=True)
    best = eligible[0]
    costs_complete = bool(candidate_metrics[best[3]].get('costs_complete', False))
    return {
        'instrument': instrument, 'decision': 'SELECTED',
        'selection_status': ('RESEARCH_SELECTED' if costs_complete
                             else 'RESEARCH_SELECTED_COSTS_DISABLED'),
        'selected_strategy_id': best[3], 'conservative_expectancy_lower_bound_r': best[0],
        'costs_complete': costs_complete, 'deployment_eligible': False,
        'rejected_candidates': rejected,
        'selection_policy': {
            'min_trades': min_trades, 'min_folds': min_folds,
            'min_positive_fold_ratio': min_positive_fold_ratio,
            'max_drawdown_r': max_drawdown_r, 'confidence_z_override': confidence_z,
            'confidence_level': 0.95,
            'confidence_method': 'one_sided_student_t_by_fold_count',
            'require_complete_costs': require_complete_costs,
            'min_wfe_pass_ratio': min_wfe_pass_ratio,
        },
    }
