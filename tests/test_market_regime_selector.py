import unittest
from datetime import datetime, timezone

from market_regime_selector import (
    MarketRegimeSelector, RegimeHysteresis, classify_market_regime,
)
from strategies.interface import MarketSnapshot


def snapshot(regime_inputs, instrument='DAX'):
    return MarketSnapshot(
        instrument=instrument,
        timestamp=datetime(2026, 1, 5, tzinfo=timezone.utc),
        timeframe='1h', price=100.0, indicators=regime_inputs,
        features={'trend_score': regime_inputs.get('trend_score', 0.5)},
    )


class MarketRegimeClassificationTests(unittest.TestCase):
    def test_classifies_strong_directional_market_as_trend(self):
        value = snapshot({'adx': 31, 'atr_pct': 0.6, 'atr_pct_percentile': 0.55,
                          'ema_slope_pct': 0.08, 'trend_score': 0.9})
        self.assertEqual(classify_market_regime(value), 'TREND')

    def test_classifies_low_adx_market_as_range(self):
        value = snapshot({'adx': 14, 'atr_pct': 0.4, 'atr_pct_percentile': 0.5,
                          'ema_slope_pct': 0.005, 'trend_score': 0.5,
                          'bb_width_pct': 0.8, 'bb_width_percentile': 0.6})
        self.assertEqual(classify_market_regime(value), 'RANGE')

    def test_low_adx_without_bollinger_width_percentile_is_transition(self):
        value = snapshot({'adx': 14, 'atr_pct': 0.4, 'atr_pct_percentile': 0.5,
                          'ema_slope_pct': 0.005, 'trend_score': 0.5})
        self.assertEqual(classify_market_regime(value), 'TRANSITION')

    def test_high_volatility_takes_precedence_over_trend(self):
        value = snapshot({'adx': 35, 'atr_pct': 1.2, 'atr_pct_percentile': 0.97,
                          'ema_slope_pct': 0.12, 'trend_score': 0.9})
        self.assertEqual(classify_market_regime(value), 'HIGH_VOLATILITY')

    def test_low_volatility_is_separate_from_range(self):
        value = snapshot({'adx': 12, 'atr_pct': 0.05, 'atr_pct_percentile': 0.04,
                          'ema_slope_pct': 0.001, 'trend_score': 0.5})
        self.assertEqual(classify_market_regime(value), 'LOW_VOLATILITY')

    def test_ambiguous_or_incomplete_inputs_return_transition_or_unknown(self):
        ambiguous = snapshot({'adx': 23, 'atr_pct': 0.4, 'atr_pct_percentile': 0.5,
                              'ema_slope_pct': 0.01, 'trend_score': 0.5})
        missing = snapshot({'adx': 20, 'atr_pct': 0.4})
        self.assertEqual(classify_market_regime(ambiguous), 'TRANSITION')
        self.assertEqual(classify_market_regime(missing), 'UNKNOWN')


class RegimeHysteresisTests(unittest.TestCase):
    def test_requires_confirmation_and_keeps_state_per_instrument(self):
        tracker = RegimeHysteresis(confirm_bars=2)
        self.assertEqual(tracker.update('DAX', 'TREND'), 'UNKNOWN')
        self.assertEqual(tracker.update('GOLD', 'RANGE'), 'UNKNOWN')
        self.assertEqual(tracker.update('DAX', 'TREND'), 'TREND')
        self.assertEqual(tracker.update('DAX', 'RANGE'), 'TREND')
        self.assertEqual(tracker.update('DAX', 'RANGE'), 'RANGE')

    def test_high_volatility_regime_overrides_previous_regime_immediately(self):
        tracker = RegimeHysteresis(confirm_bars=3)
        tracker.update('DAX', 'TREND')
        tracker.update('DAX', 'TREND')
        self.assertEqual(tracker.update('DAX', 'HIGH_VOLATILITY'), 'HIGH_VOLATILITY')

    def test_transition_and_unknown_disable_selection_immediately(self):
        tracker = RegimeHysteresis(confirm_bars=2)
        tracker.update('DAX', 'TREND')
        tracker.update('DAX', 'TREND')
        self.assertEqual(tracker.update('DAX', 'TRANSITION'), 'TRANSITION')


class RegimeAwareStrategySelectionTests(unittest.TestCase):
    def test_selects_only_from_matching_regime_history(self):
        selector = MarketRegimeSelector(confirm_bars=1, require_complete_costs=False)
        trend = snapshot({'adx': 32, 'atr_pct': 0.5, 'atr_pct_percentile': 0.5,
                          'ema_slope_pct': 0.1, 'trend_score': 0.9})
        candidates = {
            'TREND': {
                'trend_pullback': {'n_trades': 80, 'folds_evaluated': 4,
                                   'folds_with_trades': 4, 'positive_folds': 4,
                                   'expectancy_r': 0.5, 'fold_expectancy_std_r': 0.1,
                                   'max_drawdown_r': 8, 'costs_complete': False},
            },
            'RANGE': {
                'mean_reversion': {'n_trades': 90, 'folds_evaluated': 4,
                                   'folds_with_trades': 4, 'positive_folds': 4,
                                   'expectancy_r': 0.7, 'fold_expectancy_std_r': 0.1,
                                   'max_drawdown_r': 8, 'costs_complete': True},
            },
        }
        result = selector.select('DAX', trend, candidates)
        self.assertEqual(result['market_regime'], 'TREND')
        self.assertEqual(result['selection']['selected_strategy_id'], 'trend_pullback')
        self.assertEqual(result['selection']['decision'], 'SELECTED')
        self.assertFalse(result['deployment_eligible'])
        self.assertEqual(result['selection_status'], 'RESEARCH_SELECTED_COSTS_DISABLED')
        self.assertEqual(result['cost_mode'], 'disabled')
        self.assertFalse(result['costs_complete'])

    def test_cost_disabled_selection_uses_gross_metrics_and_marks_research_only(self):
        selector = MarketRegimeSelector(confirm_bars=1, cost_mode='disabled')
        trend = snapshot({'adx': 32, 'atr_pct': 0.5, 'atr_pct_percentile': 0.5,
                          'ema_slope_pct': 0.1, 'trend_score': 0.9})
        result = selector.select('DAX', trend, {
            'TREND': {'trend_pullback': {'n_trades': 80, 'folds_evaluated': 4,
                                         'folds_with_trades': 4, 'positive_folds': 3,
                                         'expectancy_r': 0.25, 'fold_expectancy_std_r': 0.1,
                                         'max_drawdown_r': 8, 'costs_complete': False}},
        })
        self.assertEqual(result['selection']['decision'], 'SELECTED')
        self.assertEqual(result['selection_status'], 'RESEARCH_SELECTED_COSTS_DISABLED')
        self.assertFalse(result['costs_complete'])
        self.assertEqual(result['cost_mode'], 'disabled')
        self.assertFalse(result['deployment_eligible'])

    def test_no_fallback_to_strategy_from_another_regime(self):
        selector = MarketRegimeSelector(confirm_bars=1, require_complete_costs=False)
        trend = snapshot({'adx': 32, 'atr_pct': 0.5, 'atr_pct_percentile': 0.5,
                          'ema_slope_pct': 0.1, 'trend_score': 0.9})
        result = selector.select('DAX', trend, {
            'RANGE': {'mean_reversion': {'n_trades': 100, 'folds_evaluated': 4,
                                         'folds_with_trades': 4, 'positive_folds': 4,
                                         'expectancy_r': 0.8, 'fold_expectancy_std_r': 0.1,
                                         'max_drawdown_r': 5, 'costs_complete': True}},
        })
        self.assertEqual(result['selection']['decision'], 'NO_STRATEGY')
        self.assertIsNone(result['selection']['selected_strategy_id'])

    def test_unknown_regime_always_returns_no_strategy(self):
        selector = MarketRegimeSelector(confirm_bars=1)
        unknown = snapshot({'adx': 20, 'atr_pct': 0.4})
        result = selector.select('DAX', unknown, {'TREND': {'x': {}}})
        self.assertEqual(result['market_regime'], 'UNKNOWN')
        self.assertEqual(result['selection']['decision'], 'NO_STRATEGY')


if __name__ == '__main__':
    unittest.main()
