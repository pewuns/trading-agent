import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from api_usage import APIUsageMonitor
from data_request_controls import interval_slot, interval_cache_is_fresh, request_slot_due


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

    def test_request_slot_is_not_due_twice(self):
        self.assertTrue(request_slot_due('15m', '202612051000', None))
        self.assertFalse(request_slot_due('15m', '202612051000', '202612051000'))
        self.assertTrue(request_slot_due('15m', '202612051015', '202612051000'))

    def test_daily_request_slot_is_once_per_utc_day(self):
        self.assertFalse(request_slot_due('1d', '20261205', '20261205'))
        self.assertTrue(request_slot_due('1d', '20261206', '20261205'))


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

    def test_quota_body_event_does_not_double_count_http_request(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = APIUsageMonitor(str(Path(directory) / 'usage.json'))
            monitor.record('twelvedata', 200, {}, error='You have run out of API credits', count_request=False)
            item = monitor.snapshot()['providers']['twelvedata']
            self.assertEqual(item['requests'], 0)
            self.assertEqual(item['rate_limit_errors'], 1)

    def test_http_429_persists_retry_after_cooldown(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'usage.json'
            monitor = APIUsageMonitor(str(path))
            before = datetime.now(timezone.utc)
            monitor.record('groq', 429, {'Retry-After': '56'})
            reloaded = APIUsageMonitor(str(path))
            item = reloaded.snapshot()['providers']['groq']
            blocked_until = datetime.fromisoformat(item['blocked_until'])
            self.assertGreaterEqual((blocked_until - before).total_seconds(), 55)
            self.assertTrue(reloaded.is_blocked('groq'))

    def test_cryptocompare_quota_uses_longest_exhausted_window(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'usage.json'
            monitor = APIUsageMonitor(str(path))
            now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
            rate_limit = {
                'calls_made': {'second': 2, 'minute': 2, 'hour': 2, 'day': 4, 'month': 50},
                'max_calls': {'second': 50, 'minute': 2000, 'hour': 100000, 'day': 4, 'month': 100},
            }
            cooldown = monitor.cryptocompare_cooldown_seconds(rate_limit, now=now)
            self.assertGreater(cooldown, 11 * 3600)
            monitor.block_provider('cryptocompare', cooldown, reason='daily quota exhausted', now=now)
            reloaded = APIUsageMonitor(str(path))
            self.assertTrue(reloaded.is_blocked('cryptocompare', now=now))
            self.assertFalse(reloaded.is_blocked('cryptocompare', now=now + timedelta(days=1)))

    def test_groq_token_usage_is_accumulated_by_day(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'usage.json'
            monitor = APIUsageMonitor(str(path))
            monitor.record_token_usage('groq', {
                'prompt_tokens': 120, 'completion_tokens': 40, 'total_tokens': 160,
            })
            monitor.record_token_usage('groq', {
                'prompt_tokens': 80, 'completion_tokens': 20, 'total_tokens': 100,
            })
            reloaded = APIUsageMonitor(str(path))
            daily = reloaded.snapshot()['providers']['groq']['daily']
            today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
            self.assertEqual(daily[today]['total_tokens'], 260)
            self.assertEqual(daily[today]['prompt_tokens'], 200)
            self.assertEqual(daily[today]['completion_tokens'], 60)

    def test_mistral_cooldown_does_not_block_groq_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = APIUsageMonitor(str(Path(directory) / 'usage.json'))
            monitor.record('mistral', 429, {'Retry-After': '120'})
            self.assertTrue(monitor.is_blocked('mistral'))
            self.assertFalse(monitor.is_blocked('groq'))

    def test_ai_token_usage_is_attributed_to_model_and_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = APIUsageMonitor(str(Path(directory) / 'usage.json'))
            monitor.record_token_usage('mistral', {
                'prompt_tokens': 20, 'completion_tokens': 10, 'total_tokens': 30,
            }, model='mistral-small-2506')
            item = monitor.snapshot()['providers']['mistral']
            today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
            self.assertEqual(item['last_model'], 'mistral-small-2506')
            self.assertEqual(item['models']['mistral-small-2506'][today]['total_tokens'], 30)
            self.assertEqual(item['daily'][today]['total_tokens'], 30)

    def test_cryptocompare_records_exact_quota_overage(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = APIUsageMonitor(str(Path(directory) / 'usage.json'))
            rate_limit = {
                'calls_made': {'second': 2, 'minute': 2, 'hour': 2, 'day': 7, 'month': 50},
                'max_calls': {'second': 50, 'minute': 2000, 'hour': 100000, 'day': 4, 'month': 100},
            }
            monitor.record_quota_details('cryptocompare', rate_limit)
            details = monitor.snapshot()['providers']['cryptocompare']['last_quota_details']
            self.assertEqual(details['day']['calls_made'], 7)
            self.assertEqual(details['day']['max_calls'], 4)
            self.assertEqual(details['day']['over_by'], 3)

    def test_twelvedata_pacing_waits_until_eight_seconds_after_last_call(self):
        with tempfile.TemporaryDirectory() as directory:
            monitor = APIUsageMonitor(str(Path(directory) / 'usage.json'))
            now = datetime.now(timezone.utc)
            monitor.data['providers'] = {'twelvedata': {'last_request_at': (now - timedelta(seconds=3)).isoformat()}}
            self.assertAlmostEqual(monitor.seconds_until_slot('twelvedata', 8, now=now), 5.0)
            self.assertEqual(monitor.seconds_until_slot('twelvedata', 8, now=now + timedelta(seconds=8)), 0.0)


if __name__ == '__main__':
    unittest.main()
