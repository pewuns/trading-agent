"""Deterministic point-in-time market regime classification and strategy routing.

This module is research-only. It does not tune strategy parameters or execute
orders. Regime state is isolated per instrument and uses confirmation hysteresis.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

from strategy_selector import select_strategy_for_instrument


REGIMES = frozenset({
    'TREND', 'RANGE', 'HIGH_VOLATILITY', 'LOW_VOLATILITY', 'TRANSITION', 'UNKNOWN',
})
SELECTABLE_REGIMES = frozenset({'TREND', 'RANGE', 'HIGH_VOLATILITY', 'LOW_VOLATILITY'})


@dataclass(frozen=True)
class RegimeThresholds:
    high_volatility_percentile: float = 0.90
    low_volatility_percentile: float = 0.10
    trend_adx_min: float = 25.0
    range_adx_max: float = 20.0
    trend_slope_min_pct: float = 0.015
    trend_score_min: float = 2.0 / 3.0
    range_bb_width_percentile_max: float = 0.75

    def __post_init__(self):
        if not 0 < self.low_volatility_percentile < self.high_volatility_percentile < 1:
            raise ValueError('volatility percentile thresholds must be ordered within (0, 1)')
        for name in ('trend_adx_min', 'range_adx_max', 'trend_slope_min_pct', 'trend_score_min'):
            value = float(getattr(self, name))
            if not math.isfinite(value) or value < 0:
                raise ValueError(f'{name} must be finite and non-negative')
        if self.trend_score_min > 1:
            raise ValueError('trend_score_min cannot exceed one')
        if not 0 <= self.range_bb_width_percentile_max <= 1:
            raise ValueError('range_bb_width_percentile_max must be in [0, 1]')


def _read_number(snapshot, key, *, feature_fallback=None):
    indicators = getattr(snapshot, 'indicators', {}) or {}
    features = getattr(snapshot, 'features', {}) or {}
    value = indicators.get(key)
    if value is None and feature_fallback:
        value = features.get(feature_fallback)
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def classify_market_regime(snapshot, thresholds: RegimeThresholds | None = None) -> str:
    """Classify one closed-bar snapshot without consulting future observations.

    ``atr_pct_percentile`` is a trailing, point-in-time percentile supplied by
    the historical snapshot builder. If absent, the classifier refuses to
    infer a volatility bucket and returns UNKNOWN rather than using a global
    fixed ATR threshold across instruments.
    """
    thresholds = thresholds or RegimeThresholds()
    adx = _read_number(snapshot, 'adx')
    atr_pct = _read_number(snapshot, 'atr_pct', feature_fallback='atr_pct')
    atr_rank = _read_number(snapshot, 'atr_pct_percentile', feature_fallback='atr_pct_percentile')
    slope = _read_number(snapshot, 'ema_slope_pct')
    trend_score = _read_number(snapshot, 'trend_score', feature_fallback='trend_score')
    bb_width_rank = _read_number(snapshot, 'bb_width_percentile')
    if any(value is None for value in (adx, atr_pct, atr_rank, slope, trend_score)):
        return 'UNKNOWN'
    if atr_pct < 0 or not 0 <= atr_rank <= 1 or not 0 <= trend_score <= 1:
        return 'UNKNOWN'
    if atr_rank >= thresholds.high_volatility_percentile:
        return 'HIGH_VOLATILITY'
    if atr_rank <= thresholds.low_volatility_percentile:
        return 'LOW_VOLATILITY'
    if adx >= thresholds.trend_adx_min and abs(slope) >= thresholds.trend_slope_min_pct:
        if trend_score >= thresholds.trend_score_min or trend_score <= 1 - thresholds.trend_score_min:
            return 'TREND'
    if adx <= thresholds.range_adx_max and bb_width_rank is not None and 0 <= bb_width_rank <= 1:
        if bb_width_rank <= thresholds.range_bb_width_percentile_max:
            return 'RANGE'
    return 'TRANSITION'


class RegimeHysteresis:
    """Require consecutive identical classifications; state is per instrument."""

    def __init__(self, confirm_bars: int = 2):
        if not isinstance(confirm_bars, int) or confirm_bars < 1:
            raise ValueError('confirm_bars must be a positive integer')
        self.confirm_bars = confirm_bars
        self._states: dict[str, dict[str, object]] = {}

    def update(self, instrument: str, candidate_regime: str) -> str:
        if not isinstance(instrument, str) or not instrument.strip():
            raise ValueError('instrument is required')
        if candidate_regime not in REGIMES:
            raise ValueError(f'unsupported market regime: {candidate_regime}')
        state = self._states.setdefault(instrument, {
            'active': 'UNKNOWN', 'pending': None, 'pending_count': 0,
        })
        if candidate_regime in ('UNKNOWN', 'TRANSITION'):
            state.update(active=candidate_regime, pending=None, pending_count=0)
            return str(state['active'])
        # Volatility spikes are risk overrides: do not wait for a second bar.
        if candidate_regime == 'HIGH_VOLATILITY':
            state.update(active=candidate_regime, pending=None, pending_count=0)
            return str(state['active'])
        if candidate_regime == state['active']:
            state.update(pending=None, pending_count=0)
            return str(state['active'])
        if candidate_regime != state['pending']:
            state.update(pending=candidate_regime, pending_count=1)
        else:
            state['pending_count'] = int(state['pending_count']) + 1
        if int(state['pending_count']) >= self.confirm_bars:
            state.update(active=candidate_regime, pending=None, pending_count=0)
        return str(state['active'])

    def active_regime(self, instrument: str) -> str:
        state = self._states.get(instrument)
        return str(state['active']) if state else 'UNKNOWN'

    def reset(self, instrument: str | None = None) -> None:
        if instrument is None:
            self._states.clear()
        else:
            self._states.pop(instrument, None)


class MarketRegimeSelector:
    """Choose a frozen strategy only from metrics for the active market regime."""

    def __init__(self, *, confirm_bars: int = 2, thresholds: RegimeThresholds | None = None,
                 require_complete_costs: bool = True, selector_options: Mapping | None = None,
                 cost_mode: str = 'included'):
        if cost_mode not in ('included', 'disabled'):
            raise ValueError("cost_mode must be 'included' or 'disabled'")
        self.cost_mode = cost_mode
        self.thresholds = thresholds or RegimeThresholds()
        self.hysteresis = RegimeHysteresis(confirm_bars=confirm_bars)
        self.require_complete_costs = bool(require_complete_costs) and cost_mode != 'disabled'
        self.selector_options = dict(selector_options or {})

    def select(self, instrument: str, snapshot, candidate_metrics_by_regime: Mapping) -> dict:
        if getattr(snapshot, 'instrument', None) != instrument:
            raise ValueError('snapshot instrument does not match selector instrument')
        raw_regime = classify_market_regime(snapshot, self.thresholds)
        active_regime = self.hysteresis.update(instrument, raw_regime)
        if active_regime not in SELECTABLE_REGIMES:
            decision = {
                'instrument': instrument, 'decision': 'NO_STRATEGY',
                'selected_strategy_id': None, 'rejected_candidates': {},
                'selection_policy': {'reason': f'non_selectable_regime:{active_regime}'},
            }
        else:
            metrics = candidate_metrics_by_regime.get(active_regime, {})
            options = dict(self.selector_options)
            options['require_complete_costs'] = self.require_complete_costs
            decision = select_strategy_for_instrument(instrument, dict(metrics), **options)
        selected = decision['decision'] == 'SELECTED'
        selected_id = decision.get('selected_strategy_id')
        selected_metrics = (candidate_metrics_by_regime.get(active_regime, {}).get(selected_id, {})
                            if selected else {})
        costs_complete = bool(selected_metrics.get('costs_complete', False)) if selected else False
        status = 'NO_STRATEGY'
        if selected:
            status = ('RESEARCH_SELECTED_COSTS_DISABLED' if self.cost_mode == 'disabled'
                      else 'RESEARCH_SELECTED' if costs_complete
                      else 'PROVISIONAL_COSTS_INCOMPLETE')
        return {
            'instrument': instrument,
            'raw_market_regime': raw_regime,
            'market_regime': active_regime,
            'selection': decision,
            'selection_status': status,
            'costs_complete': costs_complete,
            'cost_mode': self.cost_mode,
            'deployment_eligible': False,
            'regime_confirmation_bars': self.hysteresis.confirm_bars,
            'regime_policy': {
                'classification': 'deterministic_point_in_time_indicators',
                'high_volatility_percentile': self.thresholds.high_volatility_percentile,
                'low_volatility_percentile': self.thresholds.low_volatility_percentile,
                'hysteresis_confirm_bars': self.hysteresis.confirm_bars,
                'strategy_metrics_scope': 'matching_regime_only',
            },
        }
