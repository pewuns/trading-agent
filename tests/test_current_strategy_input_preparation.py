import unittest
from datetime import datetime, timezone

from strategies.current import CurrentStrategy
from strategies.interface import MarketSnapshot


class CurrentStrategyInputPreparationTests(unittest.TestCase):
    def setUp(self):
        self.feature_calls = []
        self.strategy = CurrentStrategy(
            entry_validator=lambda *args: True,
            spread_filter=lambda *args: True,
            feature_builder=self._build_features,
            support_resistance_classifier=self._classify_sr,
        )

    def _build_features(self, *args):
        self.feature_calls.append(args)
        return {"momentum": 0.75}

    @staticmethod
    def _classify_sr(indicators):
        return "LONG" if indicators["rsi"] > 50 else "SHORT"

    def test_prepare_snapshot_builds_strategy_owned_features_and_entry_context(self):
        indicators = {"price": 101.0, "rsi": 61.0}
        combined = {"trend_score": 0.7}
        divergences = ["bullish"]
        news = {"sentiment": 0.2}
        macro = {"sentiment": -0.1}
        chart = {"confidence": 0.8}
        opens = [99.0, 100.0]
        closes = [100.0, 101.0]
        weights = object()
        snapshot = self.strategy.prepare_snapshot(
            instrument="DAX",
            timestamp=datetime(2026, 12, 14, tzinfo=timezone.utc),
            timeframe="15m",
            price=101.0,
            indicators=indicators,
            combined=combined,
            regime="TREND",
            divergences=divergences,
            news_analysis=news,
            macro_analysis=macro,
            chart_ai_analysis=chart,
            feature_weights=weights,
            entry_opens=opens,
            entry_closes=closes,
        )
        self.assertIsInstance(snapshot, MarketSnapshot)
        self.assertEqual(snapshot.features, {"momentum": 0.75})
        self.assertEqual(snapshot.context["features"], {"momentum": 0.75})
        self.assertEqual(snapshot.context["support_resistance_direction"], "LONG")
        self.assertEqual(snapshot.context["entry_opens"], opens)
        self.assertEqual(snapshot.context["entry_closes"], closes)
        self.assertIs(snapshot.context["feature_weights"], weights)
        self.assertEqual(indicators["active_sr_direction"], "LONG")
        self.assertEqual(self.feature_calls, [(indicators, combined, news, divergences, macro, chart)])

    def test_prepare_snapshot_preserves_empty_entry_context(self):
        snapshot = self.strategy.prepare_snapshot(
            instrument="DAX",
            timestamp=datetime(2026, 12, 14, tzinfo=timezone.utc),
            timeframe="1h",
            price=101.0,
            indicators={"price": 101.0, "rsi": 45.0},
            combined={"trend_score": 0.4},
            regime="RANGE",
            divergences=(),
            news_analysis=None,
            macro_analysis=None,
            chart_ai_analysis=None,
            feature_weights=None,
            entry_opens=(),
            entry_closes=(),
        )
        self.assertEqual(snapshot.context["entry_opens"], ())
        self.assertEqual(snapshot.context["entry_closes"], ())
        self.assertEqual(snapshot.context["support_resistance_direction"], "SHORT")


if __name__ == "__main__":
    unittest.main()
