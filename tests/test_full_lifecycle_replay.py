import unittest
from datetime import datetime, timedelta, timezone

from signals.strategy_telemetry import build_position_bar_event, replay_position_lifecycle
from strategies.interface import ExitAction, ExitDecision


class CloseOnSecondBar:
    strategy_id = "test_strategy"

    def manage_position(self, position, snapshot, context):
        if position.bars_held >= 1:
            return ExitDecision(ExitAction.CLOSE, "strategy_exit", snapshot.price)
        return ExitDecision(ExitAction.HOLD, "hold")


def bar(index, *, open_=100.0, high=101.0, low=99.0, close=100.0, volume=10.0):
    timestamp = datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(minutes=15 * index)
    return {
        "timestamp": timestamp, "open": open_, "high": high, "low": low,
        "close": close, "volume": volume,
    }


def signal():
    return {
        "signal_id": "signal-1", "name": "DAX", "strategy_id": "test_strategy",
        "strategy_number": 99, "direction": "LONG", "entry": 100.0,
        "stop_loss": 98.0, "take_profit": 104.0, "risk_distance": 2.0,
        "timestamp": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "bars_held": 0, "mae_percent": 0.0, "mfe_percent": 0.0,
        "spread_abs_estimate": 0.0, "costs_verified": False,
    }


class FullLifecycleReplayTests(unittest.TestCase):
    def test_replays_all_bars_and_strategy_exit_after_bracket_checks(self):
        result = replay_position_lifecycle(
            signal(), [bar(0), bar(1, close=101.0)],
            strategy=CloseOnSecondBar(),
        )
        self.assertTrue(result["closed"])
        self.assertEqual(result["close"]["exit_reason"], "strategy_exit")
        self.assertEqual(result["close"]["exit_price"], 101.0)
        self.assertEqual(result["metrics"]["bars_held"], 2)

    def test_stop_wins_same_bar_tie_and_gap_fill_is_preserved(self):
        result = replay_position_lifecycle(
            signal(), [bar(0, open_=97.0, high=105.0, low=96.0, close=100.0)]
        )
        self.assertEqual(result["close"]["exit_reason"], "stop_loss")
        self.assertEqual(result["close"]["exit_price"], 97.0)

    def test_mae_mfe_and_ohlcv_fingerprint_cover_the_full_path(self):
        bars = [bar(0, low=98.5, high=102.0), bar(1, low=99.0, high=103.0)]
        first = replay_position_lifecycle(signal(), bars)
        second = replay_position_lifecycle(signal(), bars)
        self.assertEqual(first["data_quality"]["ohlcv_fingerprint"], second["data_quality"]["ohlcv_fingerprint"])
        self.assertEqual(first["deterministic_hash"], second["deterministic_hash"])
        self.assertAlmostEqual(first["metrics"]["mae_percent"], -1.5)
        self.assertAlmostEqual(first["metrics"]["mfe_percent"], 3.0)
        self.assertEqual(first["metrics"]["bars_held"], 2)
        self.assertTrue(first["data_quality"]["complete"])

    def test_rejects_non_chronological_or_duplicate_bars(self):
        with self.assertRaises(ValueError):
            replay_position_lifecycle(signal(), [bar(1), bar(0)])
        with self.assertRaises(ValueError):
            replay_position_lifecycle(signal(), [bar(0), bar(0)])

    def test_missing_volume_marks_replay_incomplete_without_fabricating_data(self):
        missing_volume = bar(0)
        missing_volume.pop("volume")
        result = replay_position_lifecycle(signal(), [missing_volume])
        self.assertFalse(result["data_quality"]["complete"])
        self.assertIn("volume", result["data_quality"]["missing_fields"])

    def test_replays_recorded_position_bar_telemetry_events(self):
        signal_data = signal()
        event = build_position_bar_event(
            signal={"signal_id": "signal-1", "name": "DAX",
                    "strategy_id": "test_strategy", "strategy_number": 99},
            bar={"timestamp": bar(0)["timestamp"], "open": 100.0,
                 "high": 101.0, "low": 99.0, "close": 100.0, "volume": 10.0},
            bar_close_time=bar(0)["timestamp"] + timedelta(minutes=15),
            bracket_result={"outcome": None}, strategy_decision=None,
            bars_held=1, mae_percent=-1.0, mfe_percent=1.0,
        )
        result = replay_position_lifecycle(signal_data, [event])
        self.assertEqual(result["data_quality"]["bar_count"], 1)
        self.assertTrue(result["data_quality"]["complete"])
        self.assertEqual(result["events"][0]["bar"]["volume"], 10.0)

    def test_forced_timeout_closes_at_explicit_mark_price(self):
        result = replay_position_lifecycle(
            signal(), [bar(0, close=101.0)],
            forced_exit={"reason": "max_age", "price": 101.0,
                         "timestamp": datetime(2026, 12, 2, tzinfo=timezone.utc)},
        )
        self.assertEqual(result["close"]["exit_reason"], "max_age")
        self.assertEqual(result["close"]["exit_price"], 101.0)
        self.assertEqual(result["close"]["close_source"], "forced")


if __name__ == "__main__":
    unittest.main()
