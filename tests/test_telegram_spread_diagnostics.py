import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytz

import agent


class NotificationAndSpreadRegressionTests(unittest.TestCase):
    def test_volatility_proxy_is_not_treated_as_real_spread_gate(self):
        accepted, source, value = agent.check_spread_real_or_proxy(
            "forex", None, 0.02
        )
        self.assertTrue(accepted)
        self.assertEqual(source, "volatility_proxy")
        self.assertEqual(value, 0.02)

    def test_real_bid_ask_spread_still_enforces_market_limit(self):
        accepted, source, value = agent.check_spread_real_or_proxy(
            "forex", {"spread_percent": 0.001, "spread_abs": 0.001}, 0.0001
        )
        self.assertFalse(accepted)
        self.assertEqual(source, "xtb_real")
        self.assertEqual(value, 0.001)

    def test_telegram_requires_semantic_ok_true(self):
        response = type("Response", (), {
            "status_code": 200,
            "json": lambda self: {"ok": False, "description": "chat not found"},
        })()
        with patch.object(agent, "TELEGRAM_TOKEN", "test-token"), \
                patch.object(agent, "TELEGRAM_CHAT_ID", "123"), \
                patch.object(agent, "http_post_with_retry", return_value=response):
            self.assertFalse(agent.send_telegram("test", add_disclaimer=False))

    def test_telegram_accepts_ok_true(self):
        response = type("Response", (), {
            "status_code": 200,
            "json": lambda self: {"ok": True, "result": {"message_id": 1}},
        })()
        with patch.object(agent, "TELEGRAM_TOKEN", "test-token"), \
                patch.object(agent, "TELEGRAM_CHAT_ID", "123"), \
                patch.object(agent, "http_post_with_retry", return_value=response):
            self.assertTrue(agent.send_telegram("test", add_disclaimer=False))

    def test_telegram_missing_credentials_fails_without_http_request(self):
        with patch.object(agent, "TELEGRAM_TOKEN", None), \
                patch.object(agent, "TELEGRAM_CHAT_ID", "123"), \
                patch.object(agent, "http_post_with_retry") as post:
            self.assertFalse(agent.send_telegram("test", add_disclaimer=False))
            post.assert_not_called()

    def test_xtb_empty_login_response_is_reported_as_no_response(self):
        client = agent.XTBClient("demo-user", "demo-password")
        with patch.object(client, "connect"), patch.object(client, "_send"), \
                patch.object(client, "_receive", return_value=None), \
                self.assertLogs("trading_bot", level="ERROR") as captured:
            self.assertFalse(client.login_session())
        self.assertIn("serwer nie zwrócił odpowiedzi", " ".join(captured.output))

    def test_daily_heartbeat_is_sent_only_once_after_success(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "heartbeat.json"
            now = datetime(2026, 12, 3, 10, 0, tzinfo=pytz.timezone("Europe/Warsaw"))
            with patch.object(agent, "send_telegram", return_value=True) as send:
                self.assertTrue(agent.send_daily_heartbeat(state_file=str(state), now=now))
                self.assertFalse(agent.send_daily_heartbeat(state_file=str(state), now=now))
            self.assertEqual(send.call_count, 1)
            self.assertEqual(json.loads(state.read_text())["sent_date"], now.date().isoformat())

    def test_failed_heartbeat_is_not_marked_as_sent(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "heartbeat.json"
            now = datetime(2026, 12, 3, 10, 0, tzinfo=pytz.timezone("Europe/Warsaw"))
            with patch.object(agent, "send_telegram", return_value=False):
                self.assertFalse(agent.send_daily_heartbeat(state_file=str(state), now=now))
            self.assertFalse(state.exists())


if __name__ == "__main__":
    unittest.main()
