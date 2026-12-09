import unittest
from unittest.mock import Mock

from data.providers.yahoo import fetch_yahoo_data


class YahooProviderTests(unittest.TestCase):
    def setUp(self):
        self.errors = []

    def log_error(self, *args):
        self.errors.append(args)

    def test_returns_aligned_ohlcv_from_chart_response(self):
        quotes = {
            "open": list(range(1, 11)),
            "high": list(range(2, 12)),
            "low": list(range(10)),
            "close": [value + 0.5 for value in range(1, 11)],
            "volume": [100] * 10,
        }
        response = Mock()
        response.json.return_value = {
            "chart": {"result": [{"indicators": {"quote": [quotes]}, "timestamp": list(range(100, 110))}]}
        }
        result = fetch_yahoo_data(
            "TEST", "15m", "5d",
            http_get_with_retry=lambda *a, **k: (response, None),
            log_data_error=self.log_error,
            align_ohlcv=lambda q, ts: {"prices": q["close"], "timestamps": ts},
        )
        self.assertEqual(result["prices"], quotes["close"])
        self.assertEqual(result["timestamps"], list(range(100, 110)))
        self.assertEqual(self.errors, [])

    def test_logs_request_failure_and_returns_none(self):
        result = fetch_yahoo_data(
            "TEST", http_get_with_retry=lambda *a, **k: (None, "timeout"),
            log_data_error=self.log_error, align_ohlcv=lambda *a: None,
        )
        self.assertIsNone(result)
        self.assertEqual(self.errors[0][0:3], ("yahoo", "TEST", "TEST"))

    def test_rejects_insufficient_aligned_candles(self):
        response = Mock()
        response.json.return_value = {
            "chart": {"result": [{"indicators": {"quote": [{}]}, "timestamp": []}]}
        }
        result = fetch_yahoo_data(
            "TEST", http_get_with_retry=lambda *a, **k: (response, None),
            log_data_error=self.log_error, align_ohlcv=lambda *a: None,
        )
        self.assertIsNone(result)
        self.assertIn("za mało wyrównanych świec", self.errors[-1][-1])

    def test_logs_malformed_chart_payload(self):
        response = Mock()
        response.json.return_value = {"chart": {"result": []}}
        result = fetch_yahoo_data(
            "TEST", http_get_with_retry=lambda *a, **k: (response, None),
            log_data_error=self.log_error, align_ohlcv=lambda *a: None,
        )
        self.assertIsNone(result)
        self.assertIn("błąd parsowania", self.errors[-1][-1])


if __name__ == "__main__":
    unittest.main()
