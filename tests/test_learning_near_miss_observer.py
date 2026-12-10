import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytz

from learning.near_miss_observer import (
    build_daily_near_miss_summary,
    record_near_miss_attempt,
    send_daily_near_miss_report,
    update_daily_scores_cache,
)


class _Logger:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, message):
        self.errors.append(message)

    def warning(self, message):
        self.warnings.append(message)


class _Tracker:
    def __init__(self):
        self.added = []

    def add(self, *args):
        self.added.append(args)


class NearMissObserverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.log_file = self.root / "near_miss.jsonl"
        self.cache_file = self.root / "scores.json"
        self.timezone = pytz.timezone("Europe/Warsaw")
        self.now = self.timezone.localize(datetime(2026, 12, 10, 12, 0))
        self.logger = _Logger()
        self.tracker = _Tracker()

    def tearDown(self):
        self.temp.cleanup()

    def test_record_attempt_appends_audit_record_with_all_diagnostics(self):
        record = record_near_miss_attempt(
            name="DAX",
            stage="filtered",
            reason="spread",
            long_conf=0.4,
            short_conf=0.2,
            direction="LONG",
            confidence=0.4,
            threshold=0.6,
            entry=None,
            atr=None,
            features=None,
            price_source="Yahoo",
            regime="TREND",
            near_miss_log_file=str(self.log_file),
            daily_scores_cache_file=str(self.cache_file),
            now_utc=datetime(2026, 12, 10, 11, tzinfo=pytz.utc),
            now_local=self.now,
            timezone=self.timezone,
            logger=self.logger,
            tracker=self.tracker,
            tracker_factory=lambda: self.tracker,
        )
        stored = json.loads(self.log_file.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(stored, record)
        self.assertEqual(stored["name"], "DAX")
        self.assertEqual(stored["stage"], "filtered")
        self.assertEqual(stored["price_source"], "Yahoo")
        self.assertEqual(stored["regime"], "TREND")
        self.assertFalse(self.cache_file.exists())
        self.assertEqual(self.tracker.added, [])

    def test_record_attempt_adds_only_scored_below_threshold_with_complete_sample(self):
        record_near_miss_attempt(
            name="DAX", stage="scored", reason="ponizej progu",
            direction="LONG", confidence=0.55, threshold=0.6,
            entry=100.0, atr=1.5, features={"trend": 0.8},
            near_miss_log_file=str(self.log_file),
            daily_scores_cache_file=str(self.cache_file),
            now_utc=datetime(2026, 12, 10, 11, tzinfo=pytz.utc),
            now_local=self.now, timezone=self.timezone, logger=self.logger,
            tracker=self.tracker, tracker_factory=lambda: self.tracker,
        )
        self.assertEqual(
            self.tracker.added,
            [("DAX", "LONG", 0.55, 100.0, 1.5, {"trend": 0.8})],
        )
        self.assertTrue(self.cache_file.exists())

    def test_record_attempt_does_not_add_incomplete_or_other_stage_samples(self):
        for stage, reason, entry, atr, features in (
            ("scored", "ponizej progu", 100.0, 1.0, None),
            ("filtered", "ponizej progu", 100.0, 1.0, {}),
            ("scored", "inne", 100.0, 1.0, {}),
            ("scored", "ponizej progu", 0, 1.0, {}),
        ):
            record_near_miss_attempt(
                name="DAX", stage=stage, reason=reason, direction="LONG",
                confidence=0.5, threshold=0.6, entry=entry, atr=atr,
                features=features, near_miss_log_file=str(self.log_file),
                daily_scores_cache_file=str(self.cache_file),
                now_utc=datetime(2026, 12, 10, 11, tzinfo=pytz.utc),
                now_local=self.now, timezone=self.timezone, logger=self.logger,
                tracker=self.tracker, tracker_factory=lambda: self.tracker,
            )
        self.assertEqual(self.tracker.added, [])

    def test_daily_cache_keeps_only_highest_confidence_per_market(self):
        update_daily_scores_cache(
            "DAX", 0.55, "LONG", 0.6, cache_file=str(self.cache_file),
            now=self.now, timezone=self.timezone, logger=self.logger,
        )
        update_daily_scores_cache(
            "DAX", 0.52, "SHORT", 0.6, cache_file=str(self.cache_file),
            now=self.now, timezone=self.timezone, logger=self.logger,
        )
        update_daily_scores_cache(
            "GOLD", 0.7, "SHORT", 0.65, cache_file=str(self.cache_file),
            now=self.now, timezone=self.timezone, logger=self.logger,
        )
        cache = json.loads(self.cache_file.read_text(encoding="utf-8"))
        self.assertEqual(cache["date"], "2026-12-10")
        self.assertEqual(cache["scores"]["DAX"]["confidence"], 0.55)
        self.assertEqual(cache["scores"]["DAX"]["direction"], "LONG")
        self.assertEqual(cache["scores"]["GOLD"]["confidence"], 0.7)

    def test_daily_cache_resets_when_local_date_changes(self):
        update_daily_scores_cache(
            "DAX", 0.9, "LONG", 0.6, cache_file=str(self.cache_file),
            now=self.now, timezone=self.timezone, logger=self.logger,
        )
        tomorrow = self.now.replace(day=11)
        update_daily_scores_cache(
            "GOLD", 0.5, "SHORT", 0.6, cache_file=str(self.cache_file),
            now=tomorrow, timezone=self.timezone, logger=self.logger,
        )
        cache = json.loads(self.cache_file.read_text(encoding="utf-8"))
        self.assertEqual(cache["date"], "2026-12-11")
        self.assertEqual(set(cache["scores"]), {"GOLD"})

    def test_summary_returns_top_three_for_today_only(self):
        self.cache_file.write_text(json.dumps({
            "date": "2026-12-10",
            "scores": {
                "DAX": {"confidence": 0.7, "direction": "LONG"},
                "GOLD": {"confidence": 0.9, "direction": "SHORT"},
                "BTC": {"confidence": 0.8, "direction": "LONG"},
                "EUR/USD": {"confidence": 0.6, "direction": "SHORT"},
            },
        }), encoding="utf-8")
        rows = build_daily_near_miss_summary(
            cache_file=str(self.cache_file), now=self.now,
            timezone=self.timezone, logger=self.logger,
        )
        self.assertEqual([row["name"] for row in rows], ["GOLD", "BTC", "DAX"])

    def test_summary_returns_empty_for_missing_stale_or_invalid_cache(self):
        self.assertEqual(build_daily_near_miss_summary(
            cache_file=str(self.cache_file), now=self.now,
            timezone=self.timezone, logger=self.logger,
        ), [])
        self.cache_file.write_text('{"date":"2026-12-09","scores":{}}')
        self.assertEqual(build_daily_near_miss_summary(
            cache_file=str(self.cache_file), now=self.now,
            timezone=self.timezone, logger=self.logger,
        ), [])
        self.cache_file.write_text("{broken")
        self.assertEqual(build_daily_near_miss_summary(
            cache_file=str(self.cache_file), now=self.now,
            timezone=self.timezone, logger=self.logger,
        ), [])
        self.assertEqual(len(self.logger.warnings), 1)

    def test_report_respects_notification_gate_and_empty_summary(self):
        calls = []
        send_daily_near_miss_report(
            should_send_notifications=lambda: False,
            build_summary=lambda: [{"name": "DAX", "confidence": 0.8}],
            confidence_threshold=0.6,
            get_notification_message=lambda message: message,
            send_telegram=lambda *args, **kwargs: calls.append((args, kwargs)),
        )
        send_daily_near_miss_report(
            should_send_notifications=lambda: True,
            build_summary=lambda: [],
            confidence_threshold=0.6,
            get_notification_message=lambda message: message,
            send_telegram=lambda *args, **kwargs: calls.append((args, kwargs)),
        )
        self.assertEqual(calls, [])

    def test_report_formats_top_three_and_sends_without_second_disclaimer(self):
        calls = []
        rows = [
            {"name": "GOLD", "direction": "SHORT", "confidence": 0.9, "threshold": 0.65},
            {"name": "DAX", "direction": "LONG", "confidence": 0.8, "threshold": None},
        ]
        send_daily_near_miss_report(
            should_send_notifications=lambda: True,
            build_summary=lambda: rows,
            confidence_threshold=0.6,
            get_notification_message=lambda message: f"mode:{message}",
            send_telegram=lambda *args, **kwargs: calls.append((args, kwargs)),
        )
        self.assertEqual(len(calls), 1)
        message = calls[0][0][0]
        self.assertIn("mode:", message)
        self.assertIn("GOLD (SHORT) - 90% (próg: 65%)", message)
        self.assertIn("DAX (LONG) - 80% (próg: 60%)", message)
        self.assertFalse(calls[0][1]["add_disclaimer"])


if __name__ == "__main__":
    unittest.main()
