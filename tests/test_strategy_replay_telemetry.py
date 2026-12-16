import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from strategies.interface import MarketSnapshot, StrategyContext
from strategies.strategy_01_current import CurrentStrategy
from strategies.strategy_01_current import calculate_current_strategy_scores
from signals.strategy_telemetry import (
    SCHEMA_VERSION,
    append_strategy_event,
    build_position_bar_event,
    build_strategy_evaluation_event,
    replay_current_strategy_event,
)


class ReadyFeatureModel:
    def is_ready(self):
        return True

    def predict_proba_up(self, features):
        return 0.8


class StrategyReplayTelemetryTests(unittest.TestCase):
    def make_snapshot(self):
        now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
        return MarketSnapshot(
            instrument="DAX",
            timestamp=now,
            timeframe="15m",
            price=105.0,
            indicators={
                "price": 105.0, "sma20": 100.0, "sma50": 98.0,
                "rsi": 60.0, "vwap": 101.0, "candlestick_patterns": [],
                "order_flow": {"delta_percent": 2.0},
                "volume_profile": {"poc": 102.0}, "atr": 2.0,
            },
            features={"momentum": 0.7},
            context={
                "combined": {"trend_score": 0.8},
                "regime": "TREND",
                "divergences": [],
                "news_analysis": {"sentiment": 0.2, "impact": "high"},
                "macro_analysis": None,
                "chart_ai_analysis": None,
                "features": {"momentum": 0.7},
                "feature_weights": ReadyFeatureModel(),
                "support_resistance_direction": None,
                "entry_opens": [104.0, 104.5],
                "entry_closes": [104.5, 105.0],
            },
        )

    def make_context(self):
        return StrategyContext(parameters={
            "confidence_threshold": 0.60,
            "total_score_points": 10.0,
            "mtf_bullish_threshold": 0.55,
            "mtf_bearish_threshold": 0.45,
            "chart_ai_min_confidence": 0.5,
            "stop_atr_multiplier": 1.5,
            "take_profit_atr_multiplier": 2.5,
            "spread_fraction": None,
        }, risk_fraction=0.01)

    def make_strategy(self):
        return CurrentStrategy(
            entry_validator=lambda *args: True,
            spread_filter=lambda *args: True,
        )

    def test_score_result_exposes_additive_component_contributions(self):
        indicators = {
            "price": 105.0, "sma20": 100.0, "sma50": 98.0,
            "rsi": 60.0, "vwap": 101.0, "candlestick_patterns": [],
            "order_flow": {"delta_percent": 2.0},
            "volume_profile": {"poc": 102.0},
        }
        result = calculate_current_strategy_scores(
            indicators=indicators, combined={"trend_score": 0.8},
            regime="TREND", divergences=[],
            news_analysis={"sentiment": 0.2, "impact": "high"},
            macro_analysis=None, chart_ai_analysis=None,
            features={}, feature_weights=None,
        )
        self.assertAlmostEqual(
            sum(item["long"] for item in result["components"].values()),
            result["long_score"],
        )
        self.assertAlmostEqual(
            sum(item["short"] for item in result["components"].values()),
            result["short_score"],
        )

    def test_event_replays_same_live_decision_including_model_blend(self):
        strategy = self.make_strategy()
        snapshot, context = self.make_snapshot(), self.make_context()
        live = strategy.evaluate(snapshot, context)
        event = build_strategy_evaluation_event(
            snapshot=snapshot,
            context=context,
            evaluation=live,
            strategy_number=1,
            strategy_id="current_mtf_v1",
            data_source="unit-test",
            spread_source="unavailable",
            spread_value=None,
            costs_verified=False,
            source_revision="test-revision",
            recorded_at=datetime(2026, 12, 16, 10, 1, tzinfo=timezone.utc),
        )
        replayed = replay_current_strategy_event(
            event, strategy=self.make_strategy(), expected_source_revision="test-revision"
        )
        self.assertEqual(event["schema_version"], SCHEMA_VERSION)
        self.assertEqual(event["strategy"]["number"], 1)
        self.assertEqual(event["strategy"]["id"], "current_mtf_v1")
        self.assertEqual(event["replay_fidelity"], "exact_live_v1")
        self.assertEqual(replayed.signal.direction, live.signal.direction)
        self.assertAlmostEqual(replayed.signal.confidence, live.signal.confidence)
        self.assertEqual(replayed.signal.position_plan.stop_loss, live.signal.position_plan.stop_loss)
        self.assertEqual(
            replayed.diagnostics["score_result"]["components"],
            live.diagnostics["score_result"]["components"],
        )
        self.assertAlmostEqual(
            replayed.diagnostics["score_result"]["feature_weights_prediction"], 0.8
        )
        with self.assertRaises(ValueError):
            replay_current_strategy_event(
                event, strategy=self.make_strategy(), expected_source_revision="different-revision"
            )

    def test_position_bar_telemetry_preserves_volume_for_replay(self):
        event = build_position_bar_event(
            signal={"signal_id": "s1", "name": "DAX", "strategy_id": "current_mtf_v1",
                    "strategy_number": 1},
            bar={"timestamp": "2026-12-16T10:00:00+00:00", "open": 100,
                 "high": 102, "low": 99, "close": 101, "volume": 1234},
            bar_close_time="2026-12-16T10:15:00+00:00",
            bracket_result={"outcome": None}, strategy_decision=None,
            bars_held=1, mae_percent=-1.0, mfe_percent=2.0,
        )
        self.assertEqual(event["bar"]["volume"], 1234)

    def test_event_writer_appends_one_valid_jsonl_record(self):
        strategy = self.make_strategy()
        snapshot, context = self.make_snapshot(), self.make_context()
        evaluation = strategy.evaluate(snapshot, context)
        event = build_strategy_evaluation_event(
            snapshot=snapshot, context=context, evaluation=evaluation,
            strategy_number=1, strategy_id="current_mtf_v1",
            recorded_at=datetime(2026, 12, 16, 10, 1, tzinfo=timezone.utc),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "strategy_events.jsonl"
            class Logger:
                def error(self, message):
                    raise AssertionError(message)
            self.assertTrue(append_strategy_event(str(path), event, Logger()))
            records = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["event_id"], event["event_id"])


if __name__ == "__main__":
    unittest.main()
