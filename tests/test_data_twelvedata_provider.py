import unittest
from unittest.mock import Mock
from datetime import datetime, timezone

from data.providers.twelvedata import fetch_twelvedata_data


class TwelveDataProviderTests(unittest.TestCase):
    def setUp(self):
        self.errors = []
        self.missing = []
        self.usage = Mock()
        self.usage.seconds_until_slot.return_value = 0
        self.sleep = Mock()
        self.http = Mock()
        self.response = Mock()
        self.response.headers = {}
        self.http.return_value = (self.response, None)

    def fetch(self, payload=None, *, api_key="test-key", interval="15m", delay=0):
        self.usage.seconds_until_slot.return_value = delay
        self.response.json.return_value = payload or {
            "values": [
                {"datetime": f"2026-01-{day:02d} 12:00:00", "open": str(day),
                 "high": str(day + 1), "low": str(day - 1), "close": str(day + .5),
                 "volume": str(day * 10)}
                for day in range(10, 0, -1)
            ]
        }
        return fetch_twelvedata_data(
            "EUR/USD", interval=interval, api_key=api_key,
            symbols={"EUR/USD": "EUR/USD"},
            interval_map={"5m": "5min", "15m": "15min", "60m": "1h", "1d": "1day"},
            outputsize_map={"5m": 100, "15m": 100, "60m": 300, "1d": 120},
            base_url="https://example.test/time_series",
            http_get_with_retry=self.http, log_data_error=lambda *a: self.errors.append(a),
            log_missing_api_key_once=lambda *a: self.missing.append(a),
            api_usage=self.usage,
            as_utc_datetime=lambda value: datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc),
            sleep=self.sleep,
        )

    def test_success_reverses_provider_order_and_returns_ohlcv(self):
        result = self.fetch()
        self.assertEqual(result["prices"], [day + .5 for day in range(1, 11)])
        self.assertEqual(result["opens"], [float(day) for day in range(1, 11)])
        self.assertEqual(result["volumes"][0], 10.0)
        self.assertEqual(result["timestamps"][0], 1767268800.0)

    def test_request_uses_existing_interval_and_outputsize_contract(self):
        self.fetch(interval="60m")
        args, kwargs = self.http.call_args
        self.assertEqual(args[0], "https://example.test/time_series")
        self.assertEqual(kwargs["params"]["interval"], "1h")
        self.assertEqual(kwargs["params"]["outputsize"], 300)
        self.assertEqual(kwargs["params"]["timezone"], "UTC")
        self.assertEqual(kwargs["timeout"], 10)
        self.assertEqual(kwargs["retries"], 2)

    def test_missing_api_key_logs_and_skips_request(self):
        self.assertIsNone(self.fetch(api_key=""))
        self.assertEqual(len(self.missing), 1)
        self.http.assert_not_called()

    def test_api_error_is_logged_and_returns_none(self):
        self.assertIsNone(self.fetch({"status": "error", "message": "invalid symbol"}))
        self.assertIn("API zwróciło błąd", self.errors[-1][-1])

    def test_quota_error_records_usage_without_counting_request(self):
        self.assertIsNone(self.fetch({"status": "error", "message": "Rate limit exceeded"}))
        self.usage.record.assert_called_once_with(
            "twelvedata", 200, {}, error="Rate limit exceeded", count_request=False
        )

    def test_invalid_rows_are_skipped_and_minimum_candles_enforced(self):
        rows = [{"datetime": "bad", "open": "1", "high": "2", "low": "0", "close": "1"}] * 10
        self.assertIsNone(self.fetch({"values": rows}))
        self.assertIn("za mało świec", self.errors[-1][-1])

    def test_pacing_delay_is_applied_before_request(self):
        self.fetch(delay=2.5)
        self.sleep.assert_called_once_with(2.5)
        self.http.assert_called_once()


if __name__ == "__main__":
    unittest.main()
