import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from data.macro_state import (
    get_cached_macro_analysis,
    is_macro_fetch_time,
    load_macro_state,
    save_macro_state,
    store_macro_events,
)


class _Logger:
    def __init__(self):
        self.warnings = []
        self.errors = []

    def warning(self, message):
        self.warnings.append(message)

    def error(self, message):
        self.errors.append(message)


class MacroStateTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.temp_dir.name, "macro_state.json")
        self.events_path = os.path.join(self.temp_dir.name, "macro_events.jsonl")
        self.logger = _Logger()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_load_defaults_and_recovers_from_invalid_json(self):
        expected = {"last_run": {}, "market_impact": {}, "analyzed_at": None}
        self.assertEqual(load_macro_state(self.state_path, self.logger), expected)
        with open(self.state_path, "w", encoding="utf-8") as handle:
            handle.write("{invalid")
        self.assertEqual(load_macro_state(self.state_path, self.logger), expected)
        self.assertEqual(len(self.logger.warnings), 1)

    def test_save_and_load_round_trip(self):
        state = {"last_run": {"morning": "2026-12-10"}, "market_impact": {"DAX": {"impact": "high"}}, "analyzed_at": "2026-12-10T07:00:00+00:00"}
        save_macro_state(state, self.state_path, self.logger)
        self.assertEqual(load_macro_state(self.state_path, self.logger), state)

    def test_event_store_appends_every_event_with_shared_fetch_timestamp(self):
        now = datetime(2026, 12, 10, 7, tzinfo=timezone.utc)
        events = [{"title": "CPI"}, {"title": "ECB"}]
        store_macro_events(events, self.events_path, self.logger, now)
        store_macro_events([{"title": "PMI"}], self.events_path, self.logger, now + timedelta(hours=1))
        with open(self.events_path, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle]
        self.assertEqual([row["event"] for row in rows], events + [{"title": "PMI"}])
        self.assertEqual(rows[0]["fetched_at"], rows[1]["fetched_at"])
        self.assertNotEqual(rows[1]["fetched_at"], rows[2]["fetched_at"])

    def test_cached_market_impact_requires_fresh_valid_analysis_timestamp(self):
        now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        state = {
            "analyzed_at": (now - timedelta(hours=2)).isoformat(),
            "market_impact": {"DAX": {"impact": "high"}},
        }
        self.assertEqual(get_cached_macro_analysis("DAX", state, 12, now), {"impact": "high"})
        self.assertIsNone(get_cached_macro_analysis("GOLD", state, 12, now))
        self.assertIsNone(get_cached_macro_analysis("DAX", state, 1, now))
        state["analyzed_at"] = "bad-date"
        self.assertIsNone(get_cached_macro_analysis("DAX", state, 12, now))

    def test_schedule_gate_uses_local_day_and_only_matching_window(self):
        now = datetime(2026, 12, 10, 7, 12)
        hours = {"morning": (7, 0), "pre_us": (14, 30)}
        self.assertTrue(is_macro_fetch_time({}, hours, now))
        self.assertFalse(is_macro_fetch_time({"last_run": {"morning": "2026-12-10"}}, hours, now))
        self.assertTrue(is_macro_fetch_time({"last_run": {"morning": "2026-12-09"}}, hours, now))
        self.assertFalse(is_macro_fetch_time({}, hours, datetime(2026, 12, 10, 8, 0)))


if __name__ == "__main__":
    unittest.main()
