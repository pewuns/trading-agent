import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from reporting.log_rotation import (
    rotate_jsonl_log,
    rotation_breakdown_key,
    write_rotation_summaries,
)


class LogRotationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)

        class Logger:
            def __init__(self):
                self.infos = []
                self.warnings = []
                self.errors = []

            def info(self, message):
                self.infos.append(message)

            def warning(self, message):
                self.warnings.append(message)

            def error(self, message):
                self.errors.append(message)

        self.logger = Logger()
        self.now_fn = lambda: self.now

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_rotation_breakdown_categorizes_provider_http_errors(self):
        key = rotation_breakdown_key(
            "data_fetch_errors.jsonl",
            {"source": "yahoo", "error": "HTTP 429 rate limited"},
        )
        self.assertEqual(key, "yahoo:HTTP 429")

    def test_rotation_breakdown_categorizes_shadow_direction_comparison(self):
        key = rotation_breakdown_key(
            "shadow_scoring_log.jsonl",
            {"production_direction": "LONG", "signal_engine_direction": "SHORT"},
        )
        self.assertEqual(key, "production=LONG,signal_engine=SHORT")

    def test_rotate_keeps_recent_and_malformed_records_and_summarizes_old(self):
        path = self.root / "data_fetch_errors.jsonl"
        old = (self.now - timedelta(days=40)).isoformat()
        recent = (self.now - timedelta(days=1)).isoformat()
        path.write_text(
            json.dumps({"timestamp": old, "source": "yahoo", "error": "HTTP 429"}) + "\n"
            + json.dumps({"timestamp": recent, "source": "yahoo", "error": "HTTP 500"}) + "\n"
            + "malformed record\n",
            encoding="utf-8",
        )

        self.assertTrue(
            rotate_jsonl_log(
                str(path), logger=self.logger, now_fn=self.now_fn
            )
        )
        remaining = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(remaining), 2)
        self.assertEqual(json.loads(remaining[0])["error"], "HTTP 500")
        self.assertEqual(remaining[1], "malformed record")

        summary_path = self.root / "data_fetch_errors_summary.jsonl"
        summary = [json.loads(line) for line in summary_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(summary[0]["total"], 1)
        self.assertEqual(summary[0]["breakdown"], {"yahoo:HTTP 429": 1})

    def test_write_summaries_combines_existing_days_and_prunes_expired_days(self):
        path = self.root / "summary.jsonl"
        expired = (self.now.date() - timedelta(days=400)).isoformat()
        retained = (self.now.date() - timedelta(days=2)).isoformat()
        path.write_text(
            json.dumps({"date": expired, "total": 9, "breakdown": {"old": 9}}) + "\n"
            + json.dumps({"date": retained, "total": 2, "breakdown": {"kept": 2}}) + "\n",
            encoding="utf-8",
        )

        self.assertTrue(
            write_rotation_summaries(
                str(path), {retained: {"new": 3}}, logger=self.logger,
                now_fn=self.now_fn,
            )
        )
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["total"], 3)
        self.assertEqual(records[0]["breakdown"], {"new": 3})

    def test_missing_log_still_prunes_summary(self):
        summary_path = self.root / "absent_summary.jsonl"
        expired = (self.now.date() - timedelta(days=400)).isoformat()
        summary_path.write_text(
            json.dumps({"date": expired, "total": 1, "breakdown": {"old": 1}}) + "\n",
            encoding="utf-8",
        )
        self.assertTrue(
            rotate_jsonl_log(
                str(self.root / "absent.jsonl"),
                logger=self.logger,
                now_fn=self.now_fn,
            )
        )
        self.assertEqual(summary_path.read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
