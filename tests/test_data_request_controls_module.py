import unittest
from datetime import datetime, timezone

from data.request_controls import (
    MAX_CACHE_AGE_SECONDS,
    interval_cache_is_fresh,
    interval_slot,
    request_slot_due,
)


class DataRequestControlsModuleTests(unittest.TestCase):
    def test_quarter_hour_slots_are_utc_aligned(self):
        before = datetime(2026, 12, 10, 10, 14, tzinfo=timezone.utc)
        after = datetime(2026, 12, 10, 10, 15, tzinfo=timezone.utc)
        self.assertEqual(interval_slot("15m", before), "202612101000")
        self.assertEqual(interval_slot("15m", after), "202612101015")

    def test_hourly_and_daily_slots_keep_existing_boundaries(self):
        hourly = datetime(2026, 12, 10, 10, 59, tzinfo=timezone.utc)
        daily = datetime(2026, 12, 10, 23, 59, tzinfo=timezone.utc)
        self.assertEqual(interval_slot("1h", hourly), "2026121010")
        self.assertEqual(interval_slot("1d", daily), "20261210")

    def test_cache_age_thresholds_remain_unchanged(self):
        self.assertEqual(MAX_CACHE_AGE_SECONDS, {
            "15m": 1800, "60m": 5400, "1d": 108000,
        })
        self.assertTrue(interval_cache_is_fresh("15m", 1800))
        self.assertFalse(interval_cache_is_fresh("15m", 1801))

    def test_request_slot_is_only_due_when_slot_changes(self):
        self.assertTrue(request_slot_due("15m", "new", "old"))
        self.assertFalse(request_slot_due("15m", "same", "same"))

    def test_naive_datetime_is_rejected(self):
        with self.assertRaises(ValueError):
            interval_slot("15m", datetime(2026, 12, 10, 10, 0))


if __name__ == "__main__":
    unittest.main()
