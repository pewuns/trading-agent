import unittest
from datetime import datetime, timezone

from strategies.interface import MarketSnapshot
from strategies.snapshot import build_market_snapshot


class NeutralSnapshotPreparationTests(unittest.TestCase):
    def setUp(self):
        self.feature_calls = []

    def _build_features(self, *args):
        self.feature_calls.append(args)
        return {"momentum": 0.75}

    @staticmethod
    def _classify_sr(indicators):
        return "LONG" if indicators["rsi"] > 50 else "SHORT"

    def test_neutral_snapshot_carries_closed_mtf_inputs_and_regime_strength(self):
        indicators = {"price": 101.0, "rsi": 61.0}
        combined = {"trend_score": 0.7}
        divergences = ["bullish"]
        news = {"sentiment": 0.2}
        macro = {"sentiment": -0.1}
        chart = {"confidence": 0.8}
        opens, closes = [99.0, 100.0], [100.0, 101.0]
        highs, lows = [101.0, 102.0], [98.0, 99.0]
        timeframes = {
            "1d": {"trend": "UP", "ema20": 99.0, "ema50": 95.0},
            "4h": {"trend": "UP", "ema20": 100.0, "ema50": 98.0},
            "1h": {"trend": "UP", "ema20": 100.5, "ema50": 99.0},
            "15m": {"trend": "UP", "ema20": 100.8, "atr": 1.0},
        }
        weights = object()
        snapshot = build_market_snapshot(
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
            entry_highs=highs,
            entry_lows=lows,
            timeframe_indicators=timeframes,
            regime_strength=27.0,
            feature_builder=self._build_features,
            support_resistance_classifier=self._classify_sr,
        )
        self.assertIsInstance(snapshot, MarketSnapshot)
        self.assertEqual(snapshot.features, {"momentum": 0.75})
        self.assertEqual(snapshot.context["timeframes"], timeframes)
        self.assertEqual(snapshot.context["regime_strength"], 27.0)
        self.assertEqual(snapshot.context["entry_highs"], highs)
        self.assertEqual(snapshot.context["entry_lows"], lows)
        self.assertEqual(snapshot.context["support_resistance_direction"], "LONG")
        self.assertIs(snapshot.context["feature_weights"], weights)
        self.assertEqual(self.feature_calls, [(indicators, combined, news, divergences, macro, chart)])

    def test_missing_optional_mtf_inputs_remain_explicitly_missing(self):
        snapshot = build_market_snapshot(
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
            feature_builder=self._build_features,
            support_resistance_classifier=self._classify_sr,
        )
        self.assertEqual(snapshot.context["timeframes"], {})
        self.assertIsNone(snapshot.context["regime_strength"])
        self.assertEqual(snapshot.context["entry_highs"], ())
        self.assertEqual(snapshot.context["entry_lows"], ())


if __name__ == "__main__":
    unittest.main()
