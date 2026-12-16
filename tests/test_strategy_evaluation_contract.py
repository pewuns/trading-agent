import unittest
from datetime import datetime, timezone

from strategies.interface import (
    MarketSnapshot, Strategy, StrategyContext, StrategyEvaluation,
)
from strategies.trend_pullback import TrendPullbackStrategy


class SharedStrategyEvaluationContractTests(unittest.TestCase):
    def setUp(self):
        self.strategy = TrendPullbackStrategy()
        self.snapshot = MarketSnapshot(
            instrument="DAX",
            timestamp=datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),
            timeframe="1h",
            price=105.0,
            indicators={
                "ema20": 104.0, "ema50": 102.0, "ema200": 98.0,
                "adx": 30.0, "rsi": 58.0, "atr": 2.0,
                "higher_tf_trend": 0.4, "pullback_long_confirmed": True,
            },
        )
        self.context = StrategyContext()

    def test_candidate_implements_the_same_evaluation_contract_as_live_strategy(self):
        self.assertIsInstance(self.strategy, Strategy)
        result = self.strategy.evaluate(self.snapshot, self.context)
        self.assertIsInstance(result, StrategyEvaluation)
        self.assertIsNotNone(result.signal)
        self.assertEqual(result.signal.strategy_id, "trend_pullback_v1")

    def test_candidate_returns_structured_rejection_without_a_signal(self):
        invalid = MarketSnapshot(
            instrument="DAX",
            timestamp=self.snapshot.timestamp,
            timeframe="1h",
            price=105.0,
            indicators={},
        )
        result = self.strategy.evaluate(invalid, self.context)
        self.assertIsInstance(result, StrategyEvaluation)
        self.assertIsNone(result.signal)
        self.assertEqual(result.rejection_stage, "strategy")
        self.assertTrue(result.rejection_reason)


if __name__ == "__main__":
    unittest.main()
