import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from reporting.market_sentiment import analyze_market_sentiment


class _Logger:
    def __init__(self):
        self.infos = []
        self.warnings = []

    def info(self, message):
        self.infos.append(message)

    def warning(self, message):
        self.warnings.append(message)


class MarketSentimentReportTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_path = str(Path(self.temp_dir.name) / "morning.json")
        self.local_now = datetime(2026, 12, 14, 7, 8)
        self.utc_now = datetime(2026, 12, 14, 6, 8)
        self.logger = _Logger()
        self.news_calls = []
        self.ai_calls = []
        self.telegram_calls = []
        self.macro_state = {"last_run": {}, "market_impact": {}, "analyzed_at": None}
        self.events = [{"title": "CPI", "source": "Calendar", "description": "Inflation"}]
        self.news = {
            "S&P500": [
                {"title": "Fed outlook", "source": "RSS", "published": "today"},
                {"title": "Fed outlook", "source": "RSS", "published": "today"},
            ]
        }

    def tearDown(self):
        self.temp_dir.cleanup()

    def run_report(self, **overrides):
        dependencies = {
            "state_path": self.state_path,
            "now_local": lambda: self.local_now,
            "now_utc": lambda: self.utc_now,
            "fetch_market_news": lambda name: self.news_calls.append(name) or self.news.get(name, []),
            "fetch_macro_data": lambda: self.events,
            "store_macro_events": lambda events: None,
            "call_groq": lambda *args, **kwargs: self.ai_calls.append((args, kwargs)) or "Brief rynkowy",
            "should_send_notifications": lambda: True,
            "send_telegram": lambda message, **kwargs: self.telegram_calls.append((message, kwargs)) or True,
            "get_notification_message": lambda message: "formatted:" + message,
            "load_macro_state": lambda: self.macro_state.copy(),
            "analyze_macro_with_ai": lambda events: {"market_impact": {"DAX": {"impact": "high"}}},
            "save_macro_state": lambda state: self.macro_state.update(state),
            "logger": self.logger,
        }
        dependencies.update(overrides)
        return analyze_market_sentiment(**dependencies)

    def test_skips_sources_when_report_was_already_sent_today(self):
        Path(self.state_path).write_text(json.dumps({"sent_date": "2026-12-14"}), encoding="utf-8")

        self.run_report()

        self.assertEqual(self.news_calls, [])
        self.assertEqual(self.ai_calls, [])
        self.assertEqual(self.telegram_calls, [])

    def test_deduplicates_news_sends_report_and_updates_macro_state(self):
        self.run_report()

        self.assertEqual(len(self.news_calls), 11)
        self.assertEqual(len(self.ai_calls), 1)
        prompt = self.ai_calls[0][0][1]
        self.assertEqual(prompt.count("Fed outlook"), 1)
        self.assertIn("[MAKRO/Calendar] CPI", prompt)
        self.assertEqual(self.ai_calls[0][1], {"max_tokens": 700})
        self.assertEqual(len(self.telegram_calls), 1)
        self.assertIn("PORANNY RAPORT RYNKOWY", self.telegram_calls[0][0])
        saved = json.loads(Path(self.state_path).read_text(encoding="utf-8"))
        self.assertEqual(saved["sent_date"], "2026-12-14")
        self.assertEqual(saved["sent_at"], self.utc_now.isoformat())
        self.assertEqual(self.macro_state["last_run"]["morning"], "2026-12-14")
        self.assertEqual(self.macro_state["market_impact"]["DAX"], {"impact": "high"})

    def test_does_not_send_or_mark_complete_when_sources_are_empty(self):
        self.news = {}
        self.events = []

        self.run_report()

        self.assertEqual(self.ai_calls, [])
        self.assertEqual(self.telegram_calls, [])
        self.assertFalse(Path(self.state_path).exists())

    def test_does_not_mark_complete_when_ai_returns_no_report(self):
        self.run_report(call_groq=lambda *args, **kwargs: None)

        self.assertEqual(self.telegram_calls, [])
        self.assertFalse(Path(self.state_path).exists())

    def test_does_not_mark_complete_when_notifications_are_disabled(self):
        self.run_report(should_send_notifications=lambda: False)

        self.assertEqual(self.telegram_calls, [])
        self.assertFalse(Path(self.state_path).exists())

    def test_does_not_mark_complete_when_telegram_does_not_confirm_delivery(self):
        self.run_report(send_telegram=lambda *args, **kwargs: False)

        self.assertFalse(Path(self.state_path).exists())


if __name__ == "__main__":
    unittest.main()
