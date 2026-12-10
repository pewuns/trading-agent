import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from learning.near_miss_store import (
    cleanup_near_miss_data,
    load_near_miss_data,
    save_near_miss_data,
)


class NearMissStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp_dir.name) / "pending.json")
        self.now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)

        class Logger:
            def __init__(self):
                self.warnings = []
                self.errors = []

            def warning(self, message):
                self.warnings.append(message)

            def error(self, message):
                self.errors.append(message)

        self.logger = Logger()

    def tearDown(self):
        self.temp_dir.cleanup()

    @staticmethod
    def normalize(value):
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def test_missing_file_returns_empty_dictionary(self):
        self.assertEqual(load_near_miss_data(self.path, self.logger), {})
        self.assertEqual(self.logger.warnings, [])

    def test_malformed_json_logs_warning_and_returns_empty_dictionary(self):
        Path(self.path).write_text("{broken")
        self.assertEqual(load_near_miss_data(self.path, self.logger), {})
        self.assertEqual(len(self.logger.warnings), 1)

    def test_non_dictionary_json_logs_format_warning(self):
        Path(self.path).write_text(json.dumps([{"signal_id": "s-1"}]))
        self.assertEqual(load_near_miss_data(self.path, self.logger), {})
        self.assertIn("oczekiwano obiektu JSON", self.logger.warnings[0])

    def test_save_without_dirty_state_is_noop(self):
        self.assertTrue(save_near_miss_data(self.path, {"s-1": {}}, False, self.logger))
        self.assertFalse(Path(self.path).exists())

    def test_save_writes_unicode_json_and_preserves_input(self):
        data = {"s-1": {"name": "ZŁOTO", "features": {"trend": "WZROST"}}}
        self.assertTrue(save_near_miss_data(self.path, data, True, self.logger))
        self.assertEqual(load_near_miss_data(self.path, self.logger), data)
        self.assertEqual(data["s-1"]["name"], "ZŁOTO")
        self.assertFalse(any(name.endswith(".tmp") for name in os.listdir(self.temp_dir.name)))

    def test_failed_atomic_replace_returns_false_and_cleans_temporary_file(self):
        with patch("learning.near_miss_store.os.replace", side_effect=OSError("replace failed")):
            self.assertFalse(
                save_near_miss_data(self.path, {"s-1": {}}, True, self.logger)
            )
        self.assertEqual(len(self.logger.errors), 1)
        self.assertEqual(os.listdir(self.temp_dir.name), [])

    def test_cleanup_keeps_only_nonexpired_nonfuture_well_formed_records(self):
        data = {
            "fresh": {"created_at": (self.now - timedelta(hours=2)).isoformat()},
            "boundary": {"created_at": (self.now - timedelta(hours=48)).isoformat()},
            "expired": {"created_at": (self.now - timedelta(hours=49)).isoformat()},
            "future": {"created_at": (self.now + timedelta(minutes=1)).isoformat()},
            "malformed": {"created_at": "not-a-date"},
            "missing": {},
        }
        kept = cleanup_near_miss_data(
            data, self.now, ttl_hours=48, max_pending=10,
            as_utc_datetime=self.normalize,
        )
        self.assertEqual(set(kept), {"fresh", "boundary"})
        self.assertEqual(set(data), {
            "fresh", "boundary", "expired", "future", "malformed", "missing"
        })

    def test_cleanup_retains_newest_records_when_over_capacity(self):
        data = {
            f"s-{hours}": {
                "created_at": (self.now - timedelta(hours=hours)).isoformat()
            }
            for hours in (1, 2, 3, 4)
        }
        kept = cleanup_near_miss_data(
            data, self.now, ttl_hours=48, max_pending=2,
            as_utc_datetime=self.normalize,
        )
        self.assertEqual(set(kept), {"s-1", "s-2"})


if __name__ == "__main__":
    unittest.main()
