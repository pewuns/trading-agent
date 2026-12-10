import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from ai.chart_state import (
    get_cached_chart_ai_analysis,
    is_chart_ai_fetch_time,
    load_chart_ai_state,
    save_chart_ai_state,
    should_skip_chart_ai_market,
)


class _Logger:
    def __init__(self):
        self.warnings = []
        self.errors = []

    def warning(self, message):
        self.warnings.append(message)

    def error(self, message):
        self.errors.append(message)


class ChartAIStateTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp_dir.name, "chart_state.json")
        self.logger = _Logger()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_missing_or_invalid_state_returns_default_shape(self):
        self.assertEqual(
            load_chart_ai_state(self.path, self.logger),
            {"last_run": None, "markets": {}},
        )
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{invalid")
        self.assertEqual(
            load_chart_ai_state(self.path, self.logger),
            {"last_run": None, "markets": {}},
        )
        self.assertEqual(len(self.logger.warnings), 1)

    def test_save_and_load_round_trip_unicode_state(self):
        state = {"last_run": "2026-12-10 15", "markets": {"WIG20": {"label": "żółć"}}}
        save_chart_ai_state(state, self.path, self.logger)
        self.assertEqual(load_chart_ai_state(self.path, self.logger), state)
        self.assertIn("żółć", open(self.path, encoding="utf-8").read())

    def test_cached_analysis_requires_valid_timestamp_and_freshness(self):
        now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        state = {"markets": {
            "DAX": {"analyzed_at": (now - timedelta(minutes=30)).isoformat(), "result": {"confidence": 0.8}},
            "GOLD": {"analyzed_at": (now - timedelta(hours=2)).isoformat(), "result": {"confidence": 0.9}},
            "OIL": {"analyzed_at": "bad-date", "result": {"confidence": 1.0}},
        }}
        self.assertEqual(get_cached_chart_ai_analysis("DAX", state, 1.5, now), {"confidence": 0.8})
        self.assertIsNone(get_cached_chart_ai_analysis("GOLD", state, 1.5, now))
        self.assertIsNone(get_cached_chart_ai_analysis("OIL", state, 1.5, now))
        self.assertIsNone(get_cached_chart_ai_analysis("EURUSD", state, 1.5, now))

    def test_future_timestamp_retains_existing_freshness_behavior(self):
        now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        state = {"markets": {"DAX": {"analyzed_at": (now + timedelta(minutes=5)).isoformat(), "result": "fresh"}}}
        self.assertEqual(get_cached_chart_ai_analysis("DAX", state, 1.5, now), "fresh")

    def test_hourly_fetch_gate_and_market_success_gate(self):
        state = {"last_run": "2026-12-10 12", "markets": {"DAX": {"last_success_hour": "2026-12-10 13"}}}
        self.assertFalse(is_chart_ai_fetch_time(state, "2026-12-10 12"))
        self.assertTrue(is_chart_ai_fetch_time(state, "2026-12-10 13"))
        self.assertTrue(should_skip_chart_ai_market(state, "DAX", "2026-12-10 13"))
        self.assertFalse(should_skip_chart_ai_market(state, "GOLD", "2026-12-10 13"))


if __name__ == "__main__":
    unittest.main()
