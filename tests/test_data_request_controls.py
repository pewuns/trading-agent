import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from data_request_controls import interval_slot, interval_cache_is_fresh
from api_usage import APIUsageMonitor


class DataRequestCadenceTests(unittest.TestCase):
    def test_15m_slot_changes_each_quarter(self):
        a = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
        b = datetime(2026, 12, 5, 10, 15, tzinfo=timezone.utc)
        self.assertNotEqual(interval_slot('15m', a), interval_slot('15m', b))

    def test_hourly_slot_changes_only_on_hour(self):
        a = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
        b = datetime(2026, 12, 5, 10, 45, tzinfo=timezone.utc)
        c = datetime(2026, 12, 5, 11, 0, tzinfo=timezone.utc)
        self.assertEqual(interval_slot('60m', a), interval_slot('60m', b))
        self.assertNotEqual(interval_slot('60m', b), interval_slot('60m', c))

    def test_daily_slot_changes_only_on_utc_day(self):
        a = datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc)
        b = datetime(2026, 12, 5, 23, 59, tzinfo=timezone.utc)
        c = datetime(2026, 12, 6, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(interval_slot('1d', a), interval_slot('1d', b))
        self.assertNotEqual(interval_slot('1d', b), interval_slot('1d', c))

    def test_stale_cache_is_not_fresh(self):
        self.assertFalse(interval_cache_is_fresh('15m', 3600))
        self.assertTrue(interval_cache_is_fresh('15m', 600))


class APIUsageMonitorTests(unittest.TestCase):
    def test_records_requests_429_and_limit_headers_without_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'usage.json'
            monitor = APIUsageMonitor(str(path))
            monitor.record('groq', 429, {
                'x-ratelimit-limit-requests': '30',
                'x-ratelimit-remaining-requests': '0',
                'x-ratelimit-reset-requests': '1m',
            })
            result = monitor.snapshot()['providers']['groq']
            self.assertEqual(result['requests'], 1)
            self.assertEqual(result['http_429'], 1)
            self.assertEqual(result['last_limits']['remaining_requests'], '0')
            self.assertNotIn('authorization', str(result).lower())


if __name__ == '__main__':
    unittest.main()
