import tempfile
import unittest
from datetime import datetime, timezone

from api_usage import APIUsageMonitor as LegacyAPIUsageMonitor
from data.api_usage import APIUsageMonitor


class DataAPIUsageModuleTests(unittest.TestCase):
    def test_legacy_import_is_the_same_monitor_class(self):
        self.assertIs(LegacyAPIUsageMonitor, APIUsageMonitor)

    def test_provider_telemetry_persists_through_package_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = APIUsageMonitor(tmp + "/usage.json")
            monitor.record(
                "mistral", 429,
                {"Retry-After": "30", "X-Ratelimit-Remaining-Req-Minute": "0"},
                operation="observer", model="mistral-small", latency_ms=12.5,
            )
            daily = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            stats = monitor.snapshot()["providers"]["mistral"]["daily"][daily]["operations"]["observer"]
            self.assertEqual(stats["requests"], 1)
            self.assertEqual(stats["http_429"], 1)
            self.assertEqual(stats["latency_ms_total"], 12.5)
            self.assertEqual(
                monitor.snapshot()["providers"]["mistral"]["last_limits"]["remaining_requests_minute"],
                "0",
            )


if __name__ == "__main__":
    unittest.main()
