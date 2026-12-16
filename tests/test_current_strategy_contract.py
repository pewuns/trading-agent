import unittest
from datetime import datetime, timezone

from strategies.current import CurrentStrategy
from strategies.interface import Direction, MarketSnapshot, Strategy, StrategyContext


class CurrentStrategyTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
        self.snapshot = MarketSnapshot(
            instrument="DAX", timestamp=self.now, timeframe="1h", price=105.0,
            indicators={
                "price": 105.0, "sma20": 100.0, "sma50": 98.0, "rsi": 60.0,
                "vwap": 101.0, "candlestick_patterns": [],
                "order_flow": {"delta_percent": 2.0},
                "volume_profile": {"poc": 102.0}, "atr": 2.0,
            },
            context={
                "combined": {"trend_score": 0.8}, "regime": "TREND",
                "divergences": [], "news_analysis": None,
                "macro_analysis": None, "chart_ai_analysis": None,
                "features": {},
            },
        )
        self.context = StrategyContext(parameters={
            "confidence_threshold": 0.60, "total_score_points": 10.0,
            "stop_atr_multiplier": 1.5, "take_profit_atr_multiplier": 2.5,
        })
        self.strategy = CurrentStrategy(
            entry_validator=lambda *args: True,
            spread_filter=lambda *args: True,
        )

    def test_current_strategy_implements_shared_strategy_contract(self):
        self.assertIsInstance(self.strategy, Strategy)
        self.assertEqual(self.strategy.strategy_id, "current_mtf_v1")


    def test_current_strategy_exposes_live_orchestration_contract_separately(self):
        from strategies.current import CurrentStrategyRuntime
        from strategies.trend_pullback import TrendPullbackStrategy

        self.assertIsInstance(self.strategy, CurrentStrategyRuntime)
        self.assertNotIsInstance(TrendPullbackStrategy(), CurrentStrategyRuntime)

    def test_valid_long_signal_preserves_legacy_score_and_risk_distances(self):
        result = self.strategy.evaluate(self.snapshot, self.context)
        self.assertIsNone(result.rejection_stage)
        self.assertEqual(result.signal.direction, Direction.LONG)
        self.assertEqual(result.signal.strategy_id, "current_mtf_v1")
        self.assertAlmostEqual(result.signal.confidence, 0.65)
        self.assertAlmostEqual(result.signal.position_plan.stop_loss, 102.0)
        self.assertAlmostEqual(result.signal.position_plan.take_profit, 110.0)
        self.assertAlmostEqual(result.score_result["long_confidence"], 0.65)

    def test_below_threshold_returns_explicit_rejection_without_signal(self):
        context = StrategyContext(parameters={
            **self.context.parameters, "confidence_threshold": 0.70,
        })
        result = self.strategy.evaluate(self.snapshot, context)
        self.assertIsNone(result.signal)
        self.assertEqual(result.rejection_stage, "scored")
        self.assertEqual(result.rejection_reason, "ponizej progu")

    def test_unconfirmed_entry_is_rejected_by_existing_entry_validator(self):
        strategy = CurrentStrategy(
            entry_validator=lambda *args: False, spread_filter=lambda *args: True,
        )
        result = strategy.evaluate(self.snapshot, self.context)
        self.assertIsNone(result.signal)
        self.assertEqual(result.rejection_stage, "filtered_entry")

    def test_spread_filter_is_applied_only_when_spread_is_observed(self):
        strategy = CurrentStrategy(
            entry_validator=lambda *args: True, spread_filter=lambda *args: False,
        )
        context = StrategyContext(parameters={
            **self.context.parameters, "spread_fraction": 0.001,
        })
        result = strategy.evaluate(self.snapshot, context)
        self.assertIsNone(result.signal)
        self.assertEqual(result.rejection_stage, "filtered_cost")


if __name__ == "__main__":
    unittest.main()
