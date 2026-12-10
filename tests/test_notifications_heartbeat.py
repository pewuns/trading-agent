import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytz

from notifications.heartbeat import send_daily_heartbeat


class _Logger:
    def __init__(self):
        self.warnings = []
        self.errors = []

    def warning(self, message):
        self.warnings.append(message)

    def error(self, message):
        self.errors.append(message)


class HeartbeatNotificationTests(unittest.TestCase):
    def setUp(self):
        self.timezone = pytz.timezone("Europe/Warsaw")
        self.now = self.timezone.localize(datetime(2026, 12, 10, 10, 30))
        self.logger = _Logger()
        self.sent = []
        self.mode = SimpleNamespace(value="PAPER")
        self.markets = ("EUR/USD", "DAX")

    def send(self, state_file, send_result=True, enabled=True, now=None):
        def send_message(message, add_disclaimer=True):
            self.sent.append((message, add_disclaimer))
            return send_result

        return send_daily_heartbeat(
            state_file=str(state_file),
            now=self.now if now is None else now,
            timezone=self.timezone,
            now_fn=datetime.now,
            mode=self.mode,
            markets=self.markets,
            should_send_notifications=lambda: enabled,
            format_message=lambda message: f"formatted:{message}",
            send_telegram=send_message,
            logger=self.logger,
        )

    def test_successful_delivery_persists_local_date_and_sends_only_once(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "heartbeat.json"

            self.assertTrue(self.send(state))
            self.assertFalse(self.send(state))

            self.assertEqual(json.loads(state.read_text())["sent_date"], "2026-12-10")
            self.assertEqual(len(self.sent), 1)
            message, add_disclaimer = self.sent[0]
            self.assertTrue(message.startswith("formatted:"))
            self.assertIn("Tryb: PAPER", message)
            self.assertIn("Instrumenty skonfigurowane: 2", message)
            self.assertFalse(add_disclaimer)

    def test_failed_delivery_does_not_persist_sent_date(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "heartbeat.json"

            self.assertFalse(self.send(state, send_result=False))

            self.assertFalse(state.exists())
            self.assertEqual(len(self.sent), 1)
            self.assertTrue(self.logger.warnings)

    def test_disabled_notifications_do_not_attempt_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "heartbeat.json"

            self.assertFalse(self.send(state, enabled=False))

            self.assertFalse(state.exists())
            self.assertEqual(self.sent, [])

    def test_existing_same_day_state_skips_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "heartbeat.json"
            state.write_text(json.dumps({"sent_date": "2026-12-10"}))

            self.assertFalse(self.send(state))

            self.assertEqual(self.sent, [])

    def test_naive_datetime_is_localized_to_configured_timezone(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "heartbeat.json"
            naive = datetime(2026, 12, 10, 10, 30)

            self.assertTrue(self.send(state, now=naive))

            self.assertEqual(json.loads(state.read_text())["sent_date"], "2026-12-10")


if __name__ == "__main__":
    unittest.main()
