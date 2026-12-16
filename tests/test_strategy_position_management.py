import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import agent
from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionState,
    StrategyContext, StrategyEvaluation, StrategySignal,
)
from strategies.registry import StrategyRegistry


class RecordingExitStrategy:
    strategy_id = "test_exit_strategy"
    strategy_number = 99

    def __init__(self):
        self.calls = []

    def generate_signal(self, snapshot, context):
        return None

    def evaluate(self, snapshot, context):
        return StrategyEvaluation(signal=None)

    def manage_position(self, position, snapshot, context):
        self.calls.append((position, snapshot, context))
        return ExitDecision(
            ExitAction.CLOSE, "strategy_exit", reference_price=100.75
        )


class StrategyPositionManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        self.manager = agent.SignalManager(
            file_path=str(Path(self.temp_dir.name) / "signals.json"),
            archive_path=str(Path(self.temp_dir.name) / "archive.jsonl"),
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_signal(self):
        created = self.now - timedelta(minutes=30)
        return {
            "signal_id": "position-1",
            "name": "BITCOIN",
            "direction": "LONG",
            "entry": 100.0,
            "stop_loss": 98.5,
            "take_profit": 102.5,
            "risk_distance": 1.5,
            "timestamp": created.isoformat(),
            "last_evaluated_at": created.isoformat(),
            "status": "open",
            "confidence": 0.6,
            "features": {},
            "mae_percent": 0.0,
            "mfe_percent": 0.0,
            "strategy_id": "test_exit_strategy",
            "strategy_number": 99,
        }

    def run_one_bar(self, signal, *, low=99.5, high=101.0, close=100.8):
        bar_time = self.now - timedelta(minutes=15)
        data = {
            "opens": [100.0],
            "highs": [high],
            "lows": [low],
            "prices": [close],
            "timestamps": [bar_time.timestamp()],
        }
        strategy = RecordingExitStrategy()
        registry = StrategyRegistry(
            strategy_factories={"test_exit_strategy": lambda: strategy},
            assignments={"BITCOIN": "test_exit_strategy"},
        )
        self.manager.signals = {signal["signal_id"]: signal}
        telemetry_path = str(Path(self.temp_dir.name) / "strategy_telemetry.jsonl")
        with patch.object(agent, "AGENT_MODE", agent.RunMode.LIVE), \
             patch.object(agent, "STRATEGY_TELEMETRY_FILE", telemetry_path), \
             patch.object(agent, "STRATEGY_REGISTRY", registry), \
             patch.object(agent, "get_price_data", return_value=(data, "test")), \
             patch.object(agent, "should_update_weights", return_value=False), \
             patch.object(agent, "should_update_threshold", return_value=False), \
             patch.object(agent, "should_record_stats", return_value=False), \
             patch.object(agent, "log_trade_outcome"), \
             patch("signals.learning_updates.apply_learning_updates"), \
             patch("signals.circuit_breaker.record_closed_trade"), \
             patch("signals.reporting.report_closed_signal"):
            self.manager.evaluate_open_signals(object(), now=self.now)
        return signal, strategy

    def test_strategy_exit_is_applied_and_keeps_lifecycle_accounting(self):
        signal, strategy = self.run_one_bar(self.make_signal())
        self.assertEqual(len(strategy.calls), 1)
        position, snapshot, context = strategy.calls[0]
        self.assertIsInstance(position, PositionState)
        self.assertEqual(position.strategy_id, "test_exit_strategy")
        self.assertEqual(position.bars_held, 0)
        self.assertIsInstance(snapshot, MarketSnapshot)
        self.assertEqual(snapshot.indicators["high"], 101.0)
        self.assertEqual(snapshot.timestamp, self.now)
        self.assertIsInstance(context, StrategyContext)
        self.assertEqual(signal["status"], "closed")
        self.assertEqual(signal["exit_reason"], "strategy_exit")
        self.assertEqual(signal["closed_price"], 100.75)
        self.assertEqual(signal["outcome"], "win")
        self.assertAlmostEqual(signal["gross_r_multiple"], 0.5)
        events = [json.loads(line) for line in Path(self.temp_dir.name, "strategy_telemetry.jsonl").read_text().splitlines()]
        self.assertEqual([event["event_type"] for event in events], ["position_bar", "position_closed"])
        self.assertEqual(events[0]["strategy_decision"]["reason"], "strategy_exit")
        self.assertFalse(events[-1]["actual_broker_fill"])

    def test_stop_loss_has_priority_over_strategy_exit(self):
        signal, strategy = self.run_one_bar(
            self.make_signal(), low=97.0, high=101.0, close=97.5
        )
        self.assertEqual(strategy.calls, [])
        self.assertEqual(signal["status"], "closed")
        self.assertEqual(signal["exit_reason"], "stop_loss")
        self.assertEqual(signal["closed_price"], 98.5)
        self.assertEqual(signal["outcome"], "loss")

    def test_registry_can_resolve_historical_strategy_id_independent_of_assignment(self):
        historical = RecordingExitStrategy()
        registry = StrategyRegistry(
            strategy_factories={
                "current_mtf_v1": lambda: RecordingExitStrategy(),
                "test_exit_strategy": lambda: historical,
            },
            assignments={"BITCOIN": "current_mtf_v1"},
        )
        resolved = registry.resolve_by_id("BITCOIN", "test_exit_strategy")
        self.assertIs(resolved, historical)
        self.assertIs(registry.resolve_by_id("BITCOIN", "test_exit_strategy"), historical)


if __name__ == "__main__":
    unittest.main()
