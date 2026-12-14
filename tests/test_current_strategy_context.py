import unittest

from strategies.current import CurrentStrategy
from strategies.interface import StrategyContext


class CurrentStrategyContextTests(unittest.TestCase):
    def setUp(self):
        self.strategy = CurrentStrategy(
            entry_validator=lambda *args: True,
            spread_filter=lambda *args: True,
        )

    def test_build_context_preserves_all_legacy_mtf_parameters_and_risk_fraction(self):
        context = self.strategy.build_context(
            confidence_threshold=0.63,
            total_score_points=10.0,
            mtf_bullish_threshold=0.55,
            mtf_bearish_threshold=0.45,
            chart_ai_min_confidence=0.5,
            stop_atr_multiplier=1.5,
            take_profit_atr_multiplier=2.5,
            spread_fraction=0.0012,
            risk_fraction=0.01,
        )
        self.assertIsInstance(context, StrategyContext)
        self.assertEqual(context.parameters, {
            "confidence_threshold": 0.63,
            "total_score_points": 10.0,
            "mtf_bullish_threshold": 0.55,
            "mtf_bearish_threshold": 0.45,
            "chart_ai_min_confidence": 0.5,
            "stop_atr_multiplier": 1.5,
            "take_profit_atr_multiplier": 2.5,
            "spread_fraction": 0.0012,
        })
        self.assertEqual(context.risk_fraction, 0.01)

    def test_build_context_preserves_missing_spread_as_none(self):
        context = self.strategy.build_context(
            confidence_threshold=0.6,
            total_score_points=10.0,
            mtf_bullish_threshold=0.55,
            mtf_bearish_threshold=0.45,
            chart_ai_min_confidence=0.5,
            stop_atr_multiplier=1.5,
            take_profit_atr_multiplier=2.5,
            spread_fraction=None,
            risk_fraction=0.01,
        )
        self.assertIsNone(context.parameters["spread_fraction"])


if __name__ == "__main__":
    unittest.main()
