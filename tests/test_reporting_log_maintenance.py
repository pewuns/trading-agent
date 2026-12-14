import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from reporting.log_maintenance import maintain_runtime_logs


class LogMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.state_file = self.root / "maintenance.json"
        self.today = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)
        self.logger = type("Logger", (), {
            "warning": lambda instance, message: None,
            "error": lambda instance, message: None,
        })()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_skips_rotation_when_maintenance_already_ran_today(self):
        self.state_file.write_text(
            json.dumps({"last_maintenance_date": "2026-12-14"}),
            encoding="utf-8",
        )
        calls = []

        result = maintain_runtime_logs(
            state_file=str(self.state_file),
            log_files=["a.jsonl", "b.jsonl"],
            rotate_log=lambda *args, **kwargs: calls.append(args[0]) or True,
            now_utc=lambda: self.today,
            logger=self.logger,
        )

        self.assertIsNone(result)
        self.assertEqual(calls, [])

    def test_rotates_all_logs_and_persists_date_after_success(self):
        calls = []

        maintain_runtime_logs(
            state_file=str(self.state_file),
            log_files=["a.jsonl", "b.jsonl"],
            rotate_log=lambda *args, **kwargs: calls.append(
                (args[0], kwargs)
            ) or True,
            now_utc=lambda: self.today,
            logger=self.logger,
        )

        self.assertEqual([item[0] for item in calls], ["a.jsonl", "b.jsonl"])
        self.assertTrue(all(item[1] == {
            "days_to_keep": 30, "max_summary_days": 365
        } for item in calls))
        self.assertEqual(
            json.loads(self.state_file.read_text(encoding="utf-8")),
            {"last_maintenance_date": "2026-12-14"},
        )

    def test_does_not_persist_date_when_any_rotation_fails(self):
        calls = []

        maintain_runtime_logs(
            state_file=str(self.state_file),
            log_files=["a.jsonl", "b.jsonl", "c.jsonl"],
            rotate_log=lambda path, **kwargs: calls.append(path) or path != "b.jsonl",
            now_utc=lambda: self.today,
            logger=self.logger,
        )

        self.assertEqual(calls, ["a.jsonl", "b.jsonl"])
        self.assertFalse(self.state_file.exists())

    def test_invalid_state_is_logged_and_maintenance_continues(self):
        self.state_file.write_text("{invalid", encoding="utf-8")
        warnings = []
        logger = type("Logger", (), {
            "warning": lambda instance, message: warnings.append(message),
            "error": lambda instance, message: None,
        })()
        calls = []

        maintain_runtime_logs(
            state_file=str(self.state_file),
            log_files=["a.jsonl"],
            rotate_log=lambda path, **kwargs: calls.append(path) or True,
            now_utc=lambda: self.today,
            logger=logger,
        )

        self.assertEqual(calls, ["a.jsonl"])
        self.assertEqual(len(warnings), 1)
        self.assertEqual(
            json.loads(self.state_file.read_text(encoding="utf-8")),
            {"last_maintenance_date": "2026-12-14"},
        )


if __name__ == "__main__":
    unittest.main()
