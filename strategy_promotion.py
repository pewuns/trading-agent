"""Sustained challenger-vs-incumbent promotion gate for frozen OOS folds.

This module never edits strategy code or enables broker execution. A passing
candidate can replace the research champion only after repeated, paired,
non-overlapping OOS evidence. Costs remain explicitly disabled/incomplete.
"""
from __future__ import annotations

import math
from statistics import mean, stdev
from typing import Any, Mapping, Sequence


_T95_ONE_SIDED = {
    2: 2.920, 3: 2.353, 4: 2.132, 5: 2.015, 6: 1.943, 7: 1.895,
    8: 1.860, 9: 1.833, 10: 1.812, 11: 1.796, 12: 1.782,
    13: 1.771, 14: 1.761, 15: 1.753, 16: 1.746, 17: 1.740,
    18: 1.734, 19: 1.729, 20: 1.725, 21: 1.721, 22: 1.717,
    23: 1.714, 24: 1.711, 25: 1.708, 26: 1.706, 27: 1.703,
    28: 1.701, 29: 1.699, 30: 1.697,
}


def _finite_metric(metrics: Mapping[str, Any], key: str, fold: Any, side: str) -> float:
    try:
        value = float(metrics[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"fold {fold}: {side}.{key} must be finite") from exc
    if not math.isfinite(value):
        raise ValueError(f"fold {fold}: {side}.{key} must be finite")
    return value


def evaluate_challenger_promotion(
    *,
    incumbent_id: str,
    challenger_id: str,
    folds: Sequence[Mapping[str, Any]],
    cost_mode: str = "disabled",
    min_consecutive_folds: int = 5,
    min_challenger_trades: int = 30,
    max_drawdown_degradation_r: float = 1.0,
    confidence_level: float = 0.95,
) -> dict[str, Any]:
    """Evaluate paired OOS results; only returns a research promotion decision.

    Each fold contains integer oos_start/oos_end bar indexes and paired
    incumbent/challenger mappings with expectancy_r, max_drawdown_r, n_trades.
    All folds must use identical OOS windows and execution policy.
    """
    if not isinstance(incumbent_id, str) or not incumbent_id.strip():
        raise ValueError("incumbent_id is required")
    if not isinstance(challenger_id, str) or not challenger_id.strip():
        raise ValueError("challenger_id is required")
    if incumbent_id == challenger_id:
        raise ValueError("incumbent and challenger must be different versions")
    if cost_mode != "disabled":
        raise ValueError("cost_mode must be disabled until reliable executable costs are available")
    if not isinstance(min_consecutive_folds, int) or min_consecutive_folds < 2:
        raise ValueError("min_consecutive_folds must be at least 2")
    if not isinstance(min_challenger_trades, int) or min_challenger_trades < 1:
        raise ValueError("min_challenger_trades must be positive")
    if (not math.isfinite(float(max_drawdown_degradation_r))
            or max_drawdown_degradation_r < 0):
        raise ValueError("max_drawdown_degradation_r must be finite and non-negative")
    if confidence_level != 0.95:
        raise ValueError("only the predeclared one-sided 95% confidence gate is supported")
    if not isinstance(folds, Sequence) or isinstance(folds, (str, bytes)):
        raise TypeError("folds must be a sequence")
    if not folds:
        raise ValueError("at least one OOS fold is required")

    rows = []
    previous_end = None
    seen_fold_ids = set()
    for row in folds:
        if not isinstance(row, Mapping):
            raise TypeError("each fold must be a mapping")
        fold_id = row.get("fold")
        if fold_id in seen_fold_ids:
            raise ValueError("fold identifiers must be unique")
        seen_fold_ids.add(fold_id)
        start, end = row.get("oos_start"), row.get("oos_end")
        if (not isinstance(start, int) or isinstance(start, bool)
                or not isinstance(end, int) or isinstance(end, bool) or end <= start):
            raise ValueError(f"fold {fold_id}: invalid OOS interval")
        if previous_end is not None and start < previous_end:
            raise ValueError("OOS windows must be chronological and non-overlapping")
        previous_end = end
        incumbent = row.get("incumbent")
        challenger = row.get("challenger")
        if not isinstance(incumbent, Mapping) or not isinstance(challenger, Mapping):
            raise ValueError(f"fold {fold_id}: paired incumbent and challenger metrics are required")
        incumbent_exp = _finite_metric(incumbent, "expectancy_r", fold_id, "incumbent")
        challenger_exp = _finite_metric(challenger, "expectancy_r", fold_id, "challenger")
        incumbent_dd = _finite_metric(incumbent, "max_drawdown_r", fold_id, "incumbent")
        challenger_dd = _finite_metric(challenger, "max_drawdown_r", fold_id, "challenger")
        try:
            incumbent_n = int(incumbent["n_trades"])
            challenger_n = int(challenger["n_trades"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"fold {fold_id}: trade counts are required") from exc
        if incumbent_n < 0 or challenger_n < 0:
            raise ValueError(f"fold {fold_id}: trade counts cannot be negative")
        rows.append({
            "fold": fold_id, "incumbent_expectancy_r": incumbent_exp,
            "challenger_expectancy_r": challenger_exp,
            "delta_expectancy_r": challenger_exp - incumbent_exp,
            "incumbent_drawdown_r": incumbent_dd,
            "challenger_drawdown_r": challenger_dd,
            "incumbent_trades": incumbent_n, "challenger_trades": challenger_n,
            "outperformed": challenger_exp > incumbent_exp,
            "drawdown_ok": challenger_dd <= incumbent_dd + max_drawdown_degradation_r,
        })

    consecutive = 0
    for row in reversed(rows):
        if row["outperformed"] and row["drawdown_ok"]:
            consecutive += 1
        else:
            break

    streak = rows[-consecutive:] if consecutive else []
    deltas = [row["delta_expectancy_r"] for row in streak]
    lower_bound = None
    if len(deltas) >= 2:
        critical = _T95_ONE_SIDED.get(len(deltas) - 1, 1.645)
        delta_std = stdev(deltas)
        lower_bound = mean(deltas) - critical * delta_std / math.sqrt(len(deltas))
    total_challenger_trades = sum(row["challenger_trades"] for row in rows)
    avg_challenger_exp = mean(row["challenger_expectancy_r"] for row in rows)
    reasons = []
    if consecutive < min_consecutive_folds:
        reasons.append("insufficient_consecutive_outperformance")
    if total_challenger_trades < min_challenger_trades:
        reasons.append("insufficient_challenger_trades")
    if avg_challenger_exp <= 0:
        reasons.append("challenger_expectancy_not_positive")
    if lower_bound is None or lower_bound <= 0:
        reasons.append("paired_expectancy_lower_bound_not_positive")
    if consecutive < len(rows):
        reasons.append("latest_oos_streak_does_not_cover_all_folds")
    if any(not row["drawdown_ok"] for row in rows[-min_consecutive_folds:]):
        reasons.append("drawdown_guardrail_failed")

    promoted = not reasons
    return {
        "decision": "PROMOTE_RESEARCH" if promoted else "KEEP_INCUMBENT",
        "incumbent_id": incumbent_id,
        "challenger_id": challenger_id,
        "consecutive_passing_folds": consecutive,
        "evaluated_folds": len(rows),
        "challenger_trades": total_challenger_trades,
        "mean_paired_expectancy_delta_r": mean(deltas) if deltas else None,
        "paired_expectancy_lower_bound_r": lower_bound,
        "confidence_level": confidence_level,
        "confidence_method": "one_sided_student_t_on_paired_fold_expectancy_deltas",
        "max_drawdown_degradation_r": max_drawdown_degradation_r,
        "cost_mode": "disabled",
        "costs_applied": False,
        "costs_complete": False,
        "deployment_eligible": False,
        "requires_untouched_holdout_and_explicit_approval": promoted,
        "reasons": reasons,
        "fold_diagnostics": rows,
    }
