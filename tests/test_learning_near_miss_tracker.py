import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from learning.near_miss_tracker import NearMissTracker


class _Logger:
    def __init__(self):
        self.errors = []
        self.warnings = []
        self.infos = []

    def error(self, message):
        self.errors.append(message)

    def warning(self, message):
        self.warnings.append(message)

    def info(self, message):
        self.infos.append(message)


class _Ledger:
    def __init__(self):
        self.events = []

    def record(self, event, event_id, payload):
        self.events.append((event, event_id, payload))
        return True


class _FeatureWeights:
    def __init__(self):
        self.updates = []
        self.n_samples = 4

    def update(self, features, went_up, weight, update_id):
        self.updates.append((features, went_up, weight, update_id))
        self.n_samples += 1
        return True


class NearMissTrackerModuleTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        self.logger = _Logger()
        self.ledger = _Ledger()
        self.market_calls = []
        self.log_records = []
        self.saved = []
        self.market_data = {
            "prices": [100.5],
            "bars": [{"timestamp": self.now - timedelta(minutes=15),
                      "high": 102.0, "low": 100.0}],
        }

    def normalize(self, value):
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def make_tracker(self, data=None, outcome=("win", 101.0), **overrides):
        values = {
            "file_path": "pending.json",
            "logger": self.logger,
            "now_fn": lambda: self.now,
            "as_utc_datetime": self.normalize,
            "load_data": lambda path, logger: dict(data or {}),
            "save_data": lambda path, rows, dirty, logger: self.saved.append(
                (path, dict(rows), dirty)
            ) or True,
            "cleanup_data": lambda rows, now, ttl_hours, max_pending, as_utc_datetime: dict(rows),
            "ttl_hours": 48,
            "max_pending": 500,
            "learning_ledger_factory": lambda path: self.ledger,
            "learning_ledger_path": "learning.jsonl",
            "markets": {"DAX": {"symbol": "DAX"}},
            "get_price_data": self.get_price_data,
            "ohlcv_bars": lambda data: data["bars"],
            "resolve_outcome": lambda *args, **kwargs: outcome,
            "min_age_hours": 1,
            "max_age_hours": 48,
            "atr_sl_mult": 1.0,
            "atr_tp_mult": 1.5,
            "sample_weight": 0.25,
            "near_miss_log_file": "near_miss.jsonl",
            "append_log_record": self.log_records.append,
        }
        values.update(overrides)
        return NearMissTracker(**values)

    def get_price_data(self, name, symbol, interval, period):
        self.market_calls.append((name, symbol, interval, period))
        return self.market_data, "test"

    def test_constructor_loads_and_cleans_pending_data(self):
        tracker = self.make_tracker({"sample": {"created_at": self.now.isoformat()}})
        self.assertIn("sample", tracker.data)
        self.assertFalse(tracker.dirty)
        self.assertEqual(tracker.file_path, "pending.json")

    def test_save_clears_dirty_only_after_success(self):
        tracker = self.make_tracker()
        tracker.data["sample"] = {"name": "DAX"}
        tracker.dirty = True
        self.assertTrue(tracker.save())
        self.assertFalse(tracker.dirty)
        self.assertEqual(self.saved[0][0], "pending.json")
        self.assertTrue(self.saved[0][2])

        failed = self.make_tracker(save_data=lambda *args: False)
        failed.dirty = True
        self.assertFalse(failed.save())
        self.assertTrue(failed.dirty)

    def test_add_records_unverified_cost_sample_and_learning_event(self):
        tracker = self.make_tracker()
        tracker.add("DAX", "LONG", 0.72, 100.0, 1.0, {"trend": 0.8})
        key, item = next(iter(tracker.data.items()))
        self.assertEqual(item["signal_id"], key)
        self.assertEqual(item["name"], "DAX")
        self.assertEqual(item["features"], {"trend": 0.8})
        self.assertFalse(item["costs_verified"])
        self.assertTrue(tracker.dirty)
        event, event_id, payload = self.ledger.events[0]
        self.assertEqual(event, "signal_created")
        self.assertEqual(event_id, f"near-miss:{key}")
        self.assertEqual(payload["source"], "near_miss")

    def test_evaluate_logs_outcome_but_never_trains_without_verified_costs(self):
        created = self.now - timedelta(hours=2)
        item = {
            "signal_id": "sample-1", "name": "DAX", "direction": "LONG",
            "confidence": 0.72, "features": {"trend": 0.8}, "costs_verified": False,
            "created_at": created.isoformat(),
        }
        tracker = self.make_tracker({"sample-1": item})
        weights = _FeatureWeights()
        tracker.evaluate(weights, now=self.now)

        self.assertEqual(tracker.data, {})
        self.assertEqual(len(self.market_calls), 1)
        self.assertEqual(weights.updates, [])
        self.assertEqual([row[0] for row in self.ledger.events], ["outcome_resolved"])
        self.assertEqual(self.log_records[0]["reason"], "win")

    def test_evaluate_trains_only_when_costs_are_verified_and_records_model_update(self):
        created = self.now - timedelta(hours=2)
        item = {
            "signal_id": "sample-2", "name": "DAX", "direction": "LONG",
            "confidence": 0.72, "features": {"trend": 0.8}, "costs_verified": True,
            "created_at": created.isoformat(),
        }
        tracker = self.make_tracker({"sample-2": item})
        weights = _FeatureWeights()
        tracker.evaluate(weights, now=self.now)

        self.assertEqual(
            weights.updates,
            [({"trend": 0.8}, True, 0.25, "near-miss:sample-2:feature")],
        )
        self.assertEqual(
            [row[0] for row in self.ledger.events],
            ["outcome_resolved", "model_update"],
        )
        self.assertEqual(self.ledger.events[-1][2]["model_samples"], 5)

    def test_immature_samples_are_not_fetched_or_removed(self):
        created = self.now - timedelta(minutes=30)
        item = {
            "signal_id": "young", "name": "DAX", "direction": "SHORT",
            "confidence": 0.6, "features": {}, "created_at": created.isoformat(),
        }
        tracker = self.make_tracker({"young": item})
        tracker.evaluate(_FeatureWeights(), now=self.now)
        self.assertIn("young", tracker.data)
        self.assertEqual(self.market_calls, [])
        self.assertEqual(self.ledger.events, [])

    def test_malformed_timestamp_and_unknown_market_are_discarded(self):
        tracker = self.make_tracker({
            "bad-time": {"created_at": "not-a-date"},
            "unknown": {
                "created_at": (self.now - timedelta(hours=2)).isoformat(),
                "name": "UNKNOWN",
            },
        })
        tracker.evaluate(_FeatureWeights(), now=self.now)
        self.assertEqual(tracker.data, {})
        self.assertEqual(self.market_calls, [])

    def test_missing_market_data_is_retained_until_maximum_age(self):
        created = self.now - timedelta(hours=2)
        item = {
            "signal_id": "no-data", "name": "DAX", "direction": "LONG",
            "confidence": 0.6, "features": {}, "created_at": created.isoformat(),
        }
        tracker = self.make_tracker(
            {"no-data": item},
            get_price_data=lambda *args: (None, "missing"),
        )
        tracker.evaluate(_FeatureWeights(), now=self.now)
        self.assertIn("no-data", tracker.data)

    def test_multiple_samples_for_same_market_share_one_price_fetch(self):
        created = self.now - timedelta(hours=2)
        rows = {
            f"sample-{index}": {
                "signal_id": f"sample-{index}", "name": "DAX",
                "direction": "LONG", "confidence": 0.7,
                "features": {}, "costs_verified": False,
                "created_at": created.isoformat(),
            }
            for index in range(2)
        }
        tracker = self.make_tracker(rows)
        tracker.evaluate(_FeatureWeights(), now=self.now)
        self.assertEqual(len(self.market_calls), 1)


if __name__ == "__main__":
    unittest.main()
