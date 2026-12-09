import unittest
from unittest.mock import Mock

from data.providers.cryptocompare import fetch_cryptocompare_data


class CryptoCompareProviderTests(unittest.TestCase):
    def setUp(self):
        self.errors = []
        self.missing = []
        self.api_usage = Mock()

    def log_error(self, *args):
        self.errors.append(args)

    def missing_key(self, *args):
        self.missing.append(args)

    def fetch(self, response=None, error=None, **kwargs):
        return fetch_cryptocompare_data(
            "BITCOIN", interval="15m", api_key="test-key",
            symbols={"BITCOIN": "BTC"},
            base_url="https://example.test/data/v2",
            http_get_with_retry=lambda *a, **k: (response, error),
            log_data_error=self.log_error,
            log_missing_api_key_once=self.missing_key,
            api_usage=self.api_usage,
            **kwargs,
        )

    def test_success_parses_ohlcv_and_skips_zero_fillers(self):
        rows = [
            {"open": 0, "high": 0, "low": 0, "close": 0, "volumeto": 0, "time": 0}
        ] + [
            {"open": i, "high": i + 1, "low": i - 1, "close": i + .5,
             "volumeto": i * 10, "time": 1000 + i}
            for i in range(1, 11)
        ]
        response = Mock()
        response.headers = {}
        response.json.return_value = {"Response": "Success", "Data": {"Data": rows}}
        result = self.fetch(response)
        self.assertEqual(len(result["prices"]), 10)
        self.assertEqual(result["prices"][0], 1.5)
        self.assertEqual(result["opens"][-1], 10)
        self.assertEqual(result["timestamps"][-1], 1010)

    def test_missing_api_key_uses_one_time_logger_and_returns_none(self):
        result = fetch_cryptocompare_data(
            "BITCOIN", api_key="", symbols={"BITCOIN": "BTC"},
            base_url="https://example.test", http_get_with_retry=Mock(),
            log_data_error=self.log_error, log_missing_api_key_once=self.missing_key,
            api_usage=self.api_usage,
        )
        self.assertIsNone(result)
        self.assertEqual(len(self.missing), 1)
        self.assertEqual(self.errors, [])

    def test_unknown_interval_logs_and_returns_none(self):
        result = self.fetch(interval="2m")
        self.assertIsNone(result)
        self.assertIn("nieznany interwał", self.errors[-1][-1])

    def test_http_failure_is_logged(self):
        result = self.fetch(error="timeout")
        self.assertIsNone(result)
        self.assertEqual(self.errors[-1][0:3], ("cryptocompare", "BITCOIN", "BTC"))

    def test_quota_error_updates_usage_and_blocks_provider(self):
        response = Mock()
        response.headers = {}
        response.json.return_value = {
            "Response": "Error", "Message": "Rate limit exceeded",
            "RateLimit": {"calls_made": 100, "calls_left": 0},
        }
        result = self.fetch(response)
        self.assertIsNone(result)
        self.api_usage.record.assert_called_once()
        self.api_usage.record_quota_details.assert_called_once()
        self.api_usage.cryptocompare_cooldown_seconds.assert_called_once()
        self.api_usage.block_provider.assert_called_once()

    def test_insufficient_rows_are_rejected(self):
        response = Mock()
        response.headers = {}
        response.json.return_value = {
            "Response": "Success",
            "Data": {"Data": [{"open": 1, "high": 2, "low": 0, "close": 1, "time": 1}] * 9},
        }
        result = self.fetch(response)
        self.assertIsNone(result)
        self.assertIn("za mało świec", self.errors[-1][-1])


if __name__ == "__main__":
    unittest.main()
