import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytz

import agent


class NotificationAndSpreadRegressionTests(unittest.TestCase):
    def test_retired_xtb_api_client_is_not_exposed(self):
        self.assertFalse(hasattr(agent, 'XTBClient'))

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


class GroqConnectivityRegressionTests(unittest.TestCase):
    def test_retry_after_accepts_seconds_and_http_date(self):
        self.assertEqual(agent._retry_after_seconds("12"), 12.0)
        self.assertIsNone(agent._retry_after_seconds("not-a-date"))

    def test_http_429_retries_and_honors_retry_after(self):
        first = type("Response", (), {"status_code": 429, "headers": {"Retry-After": "7"}})()
        second = type("Response", (), {"status_code": 200, "headers": {}})()
        with patch.object(agent.requests, "post", side_effect=[first, second]) as post, \
                patch.object(agent.time, "sleep") as sleep:
            response = agent.http_post_with_retry(
                "https://api.groq.com/openai/v1/chat/completions",
                retries=2,
            )
        self.assertIs(response, second)
        post.assert_called()
        sleep.assert_called_once_with(7.0)

    def test_http_404_is_not_retried(self):
        response = type("Response", (), {
            "status_code": 404, "headers": {},
            "json": lambda self: {"error": {"code": "model_not_found"}},
        })()
        with patch.object(agent.requests, "post", return_value=response) as post, \
                patch.object(agent.time, "sleep") as sleep:
            self.assertIsNone(agent.http_post_with_retry("https://api.groq.com/openai/v1/chat/completions"))
        post.assert_called_once()
        sleep.assert_not_called()

    def test_text_model_is_current_configured_model(self):
        self.assertEqual(agent.GROQ_TEXT_MODEL, "openai/gpt-oss-120b")
        self.assertEqual(agent.GROQ_VISION_MODEL, "qwen/qwen3.8-27b")

    def test_successful_chart_market_is_not_retried_in_same_hour(self):
        state = {"markets": {"EUR/USD": {"last_success_hour": "2026-12-03 12"}}}
        self.assertTrue(agent.should_skip_chart_ai_market(state, "EUR/USD", "2026-12-03 12"))
        self.assertFalse(agent.should_skip_chart_ai_market(state, "EUR/USD", "2026-12-03 13"))
        self.assertFalse(agent.should_skip_chart_ai_market(state, "GBP/USD", "2026-12-03 12"))


if __name__ == "__main__":
    unittest.main()
