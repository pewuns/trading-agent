import tempfile
import unittest
from datetime import datetime, timezone
from api_usage import APIUsageMonitor


class APIUsageTelemetryTests(unittest.TestCase):
    def test_mistral_minute_headers_are_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = APIUsageMonitor(tmp + "/usage.json")
            monitor.record("mistral", 429, {
                "X-Ratelimit-Limit-Req-Minute": "0",
                "X-Ratelimit-Remaining-Req-Minute": "0",
                "X-Ratelimit-Limit-Tokens-Minute": "100000",
                "X-Ratelimit-Remaining-Tokens-Minute": "0",
                "Retry-After": "30",
            }, operation="vision", model="mistral-small")
            limits = monitor.snapshot()["providers"]["mistral"]["last_limits"]
            self.assertEqual(limits["limit_requests_minute"], "0")
            self.assertEqual(limits["remaining_requests_minute"], "0")
            self.assertEqual(limits["limit_tokens_minute"], "100000")
            self.assertEqual(limits["remaining_tokens_minute"], "0")

    def test_operation_telemetry_tracks_errors_latency_and_request_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = APIUsageMonitor(tmp + "/usage.json")
            monitor.record("groq", 200, operation="vision", model="vision-model",
                           latency_ms=125.5,
                           request_metadata={"image_count": 3, "image_bytes": 1200,
                                             "prompt_chars": 800, "max_tokens": 1000})
            monitor.record_token_usage("groq", {
                "prompt_tokens": 900, "completion_tokens": 100, "total_tokens": 1000
            }, model="vision-model", operation="vision")
            stats = monitor.snapshot()["providers"]["groq"]["daily"][
                datetime.now(timezone.utc).strftime("%Y-%m-%d")
            ]["operations"]["vision"]
            self.assertEqual(stats["requests"], 1)
            self.assertEqual(stats["latency_ms_total"], 125.5)
            self.assertEqual(stats["request_metadata_totals"]["image_count"], 3)
            self.assertEqual(stats["prompt_tokens"], 900)
            self.assertEqual(stats["completion_tokens"], 100)
            self.assertEqual(stats["total_tokens"], 1000)

    def test_operation_error_counters_are_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = APIUsageMonitor(tmp + "/usage.json")
            monitor.record("mistral", 429, operation="news", error="HTTP 429")
            stats = monitor.snapshot()["providers"]["mistral"]["daily"][
                datetime.now(timezone.utc).strftime("%Y-%m-%d")
            ]["operations"]["news"]
            self.assertEqual(stats["requests"], 1)
            self.assertEqual(stats["http_429"], 1)


if __name__ == "__main__":
    unittest.main()
