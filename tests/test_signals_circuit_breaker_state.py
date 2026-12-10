import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from signals.circuit_breaker import CircuitBreaker


class CircuitBreakerStateTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp_dir.name, "breaker.json")
        self.now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)

        def utc_datetime(value):
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)

        def warsaw_bounds(now):
            day = now.replace(hour=0, minute=0, second=0, microsecond=0)
            week = day - timedelta(days=day.weekday())
            return day, week

        class Logger:
            def __init__(self):
                self.warnings = []
                self.errors = []

            def warning(self, message):
                self.warnings.append(message)

            def error(self, message):
                self.errors.append(message)

        self.logger = Logger()
        self.breaker = CircuitBreaker(
            self.path, -3.0, -6.0, utc_datetime, warsaw_bounds, self.logger
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_records_trade_and_persists_timestamp_and_r(self):
        self.breaker.record_trade(-1.25, timestamp=self.now.isoformat())
        with open(self.path, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["trades"], [
            {"timestamp": self.now.isoformat(), "r_multiple": -1.25}
        ])

    def test_loads_existing_state_and_ignores_malformed_trade_in_sums(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"trades": [
                {"timestamp": self.now.isoformat(), "r_multiple": -2.0},
                {"timestamp": "bad", "r_multiple": -100.0},
            ]}, handle)
        self.breaker = CircuitBreaker(
            self.path, -3.0, -6.0,
            lambda value: value if value.tzinfo else value.replace(tzinfo=timezone.utc),
            lambda now: (now.replace(hour=0, minute=0, second=0, microsecond=0),
                         now.replace(hour=0, minute=0, second=0, microsecond=0)),
            self.logger,
        )
        self.assertEqual(self.breaker._sum_r_since(self.now - timedelta(days=1)), -2.0)

    def test_daily_limit_is_inclusive_and_precedes_weekly_limit(self):
        self.breaker.state["trades"] = [
            {"timestamp": self.now.isoformat(), "r_multiple": -3.0}
        ]
        tripped, reason = self.breaker.is_tripped(self.now)
        self.assertTrue(tripped)
        self.assertIn("Dzienny limit", reason)

    def test_old_trades_are_pruned_when_saved(self):
        old = (self.now - timedelta(days=91)).isoformat()
        recent = (self.now - timedelta(days=1)).isoformat()
        self.breaker.state["trades"] = [
            {"timestamp": old, "r_multiple": -1.0},
            {"timestamp": recent, "r_multiple": -0.5},
        ]
        self.breaker.save()
        self.assertEqual([t["timestamp"] for t in self.breaker.state["trades"]], [recent])


if __name__ == "__main__":
    unittest.main()
