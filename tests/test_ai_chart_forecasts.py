import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from ai.chart_forecasts import evaluate_vision_forecasts


class _Logger:
    def __init__(self):
        self.warnings = []

    def warning(self, message):
        self.warnings.append(message)


class VisionForecastEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp_dir.name, "vision_forecasts.jsonl")
        self.logger = _Logger()
        self.now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _write(self, records):
        with open(self.path, "w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record) + "\n")

    def _read(self):
        with open(self.path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def test_missing_file_is_a_noop(self):
        self.assertIsNone(
            evaluate_vision_forecasts({"DAX": 101}, self.path, self.logger, now=self.now)
        )
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.logger.warnings, [])

    def test_only_due_forecasts_with_available_prices_are_evaluated(self):
        due = (self.now - timedelta(minutes=31)).isoformat()
        recent = (self.now - timedelta(minutes=29)).isoformat()
        self._write([
            {"market": "DAX", "created_at": due, "entry_price": 100, "prediction_30min": "up"},
            {"market": "GOLD", "created_at": recent, "entry_price": 200, "prediction_30min": "down"},
            {"market": "BTC", "created_at": due, "entry_price": 300, "prediction_30min": "up"},
        ])

        evaluate_vision_forecasts({"DAX": 101, "GOLD": 199}, self.path, self.logger, now=self.now)

        rows = self._read()
        self.assertEqual(rows[0]["actual_direction"], "up")
        self.assertTrue(rows[0]["correct"])
        self.assertEqual(rows[0]["evaluated_at"], self.now.isoformat())
        self.assertNotIn("evaluated_at", rows[1])
        self.assertNotIn("evaluated_at", rows[2])

    def test_naive_created_timestamp_is_interpreted_as_utc(self):
        created = (self.now - timedelta(minutes=30)).replace(tzinfo=None).isoformat()
        self._write([{
            "market": "EURUSD", "created_at": created, "entry_price": 1.1,
            "prediction_30min": "down",
        }])

        evaluate_vision_forecasts({"EURUSD": 1.09}, self.path, self.logger, now=self.now)

        row = self._read()[0]
        self.assertEqual(row["actual_direction"], "down")
        self.assertTrue(row["correct"])

    def test_existing_evaluations_are_preserved(self):
        record = {
            "market": "DAX", "created_at": (self.now - timedelta(hours=1)).isoformat(),
            "entry_price": 100, "prediction_30min": "up",
            "evaluated_at": "2026-12-11T11:30:00+00:00", "correct": False,
        }
        self._write([record])

        evaluate_vision_forecasts({"DAX": 101}, self.path, self.logger, now=self.now)

        self.assertEqual(self._read(), [record])

    def test_invalid_forecast_is_preserved_without_aborting_other_rows(self):
        valid = {
            "market": "DAX", "created_at": (self.now - timedelta(minutes=31)).isoformat(),
            "entry_price": 100, "prediction_30min": "up",
        }
        invalid = {"market": "GOLD", "created_at": "not-a-date"}
        self._write([invalid, valid])

        evaluate_vision_forecasts({"DAX": 101, "GOLD": 200}, self.path, self.logger, now=self.now)

        rows = self._read()
        self.assertEqual(rows[0], invalid)
        self.assertTrue(rows[1]["correct"])

    def test_unreadable_jsonl_is_left_unchanged_and_warned(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{invalid json}\n")

        evaluate_vision_forecasts({"DAX": 101}, self.path, self.logger, now=self.now)

        self.assertEqual(open(self.path, encoding="utf-8").read(), "{invalid json}\n")
        self.assertEqual(len(self.logger.warnings), 1)


if __name__ == "__main__":
    unittest.main()
