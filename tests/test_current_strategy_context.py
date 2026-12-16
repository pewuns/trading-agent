import unittest
from datetime import datetime, timezone

from strategies.interface import MarketSnapshot, StrategyContext
from strategies.strategy_01_current import CurrentStrategy


class CurrentStrategyContextTests(unittest.TestCase):
    def test_runtime_supplies_policy_context_directly_to_strategy(self):
        strategy = CurrentStrategy(
            entry_validator=lambda *args: True,
            spread_filter=lambda *args: True,
        )
        snapshot = MarketSnapshot(
            instrument="DAX",
            timestamp=datetime(2026, 12, 14, tzinfo=timezone.utc),
            timeframe="15m",
            price=105.0,
            indicators={
                "price": 105.0, "sma20": 100.0, "sma50": 98.0, "rsi": 60.0,
                "vwap": 101.0, "candlestick_patterns": [],
                "order_flow": {"delta_percent": 2.0},
                "volume_profile": {"poc": 102.0}, "atr": 2.0,
            },
            context={
                "combined": {"trend_score": 0.8}, "regime": "TREND",
                "divergences": [], "news_analysis": None, "macro_analysis": None,
                "chart_ai_analysis": None, "features": {},
                "entry_opens": [104.0, 104.5], "entry_closes": [104.5, 105.0],
            },
        )
        context = StrategyContext(
            parameters={
                "confidence_threshold": 0.63, "total_score_points": 10.0,
                "mtf_bullish_threshold": 0.55, "mtf_bearish_threshold": 0.45,
                "chart_ai_min_confidence": 0.5, "stop_atr_multiplier": 1.5,
                "take_profit_atr_multiplier": 2.5, "spread_fraction": None,
            },
            risk_fraction=0.01,
        )
        result = strategy.evaluate(snapshot, context)
        self.assertIsNotNone(result.signal)
        self.assertEqual(result.threshold, 0.63)
        self.assertEqual(result.signal.position_plan.risk_fraction, 0.01)
        self.assertFalse(hasattr(strategy, "build_context"))


if __name__ == "__main__":
    unittest.main()
