import unittest
from datetime import datetime
from types import SimpleNamespace

import pytz

from reporting.periodic_reports import (
    generate_monthly_report,
    generate_weekly_report,
)


class PeriodicReportTests(unittest.TestCase):
    def setUp(self):
        self.timezone = pytz.timezone("Europe/Warsaw")
        self.now = self.timezone.localize(datetime(2026, 12, 10, 12, 0))
        self.ai_calls = []
        self.telegram_calls = []

    def call_ai(self, *args, **kwargs):
        self.ai_calls.append((args, kwargs))
        return "Analiza raportowa"

    def send_telegram(self, message):
        self.telegram_calls.append(message)

    def test_weekly_report_filters_current_iso_week_and_counts_closed_results(self):
        signals = {
            "win": {"timestamp": "2026-12-08T10:00:00+01:00", "outcome": "win"},
            "loss": {"timestamp": "2026-12-09T10:00:00+01:00", "outcome": "loss"},
            "open": {"timestamp": "2026-12-10T10:00:00+01:00", "outcome": "open"},
            "old": {"timestamp": "2026-12-01T10:00:00+01:00", "outcome": "win"},
            "bad": {"timestamp": "not-a-date", "outcome": "loss"},
        }
        generate_weekly_report(
            signals=signals,
            now=self.now,
            call_ai=self.call_ai,
            send_telegram=self.send_telegram,
        )

        args, kwargs = self.ai_calls[0]
        self.assertEqual(args[0], "Analityk rynkowy.")
        self.assertIn("Sygnały: 3", args[1])
        self.assertIn("Trafność zamkniętych sygnałów: 1/2", args[1])
        self.assertEqual(kwargs, {"max_tokens": 500})
        self.assertEqual(
            self.telegram_calls,
            ["📊 *RAPORT TYGODNIOWY*\n\nAnaliza raportowa"],
        )

    def test_weekly_report_uses_no_closed_marker_when_week_has_no_closed_signals(self):
        generate_weekly_report(
            signals={"open": {"timestamp": "2026-12-10T10:00:00+01:00", "outcome": "open"}},
            now=self.now,
            call_ai=self.call_ai,
            send_telegram=self.send_telegram,
        )
        self.assertIn("brak zamkniętych", self.ai_calls[0][0][1])

    def test_weekly_report_does_not_send_when_ai_returns_empty(self):
        generate_weekly_report(
            signals={},
            now=self.now,
            call_ai=lambda *args, **kwargs: None,
            send_telegram=self.send_telegram,
        )
        self.assertEqual(self.telegram_calls, [])

    def test_monthly_report_counts_all_closed_results_and_total_signals(self):
        signals = {
            "one": {"outcome": "win"},
            "two": {"outcome": "win"},
            "three": {"outcome": "loss"},
            "four": {"outcome": "open"},
        }
        generate_monthly_report(
            signals=signals,
            call_ai=self.call_ai,
            send_telegram=self.send_telegram,
        )
        args, kwargs = self.ai_calls[0]
        self.assertEqual(args[0], "Analityk rynkowy.")
        self.assertIn("Sygnały: 4", args[1])
        self.assertIn("Wygrane: 2, przegrane: 1", args[1])
        self.assertEqual(kwargs, {"max_tokens": 600})
        self.assertEqual(
            self.telegram_calls,
            ["📊 *RAPORT MIESIĘCZNY*\n\nAnaliza raportowa"],
        )

    def test_monthly_report_does_not_send_when_ai_returns_empty(self):
        generate_monthly_report(
            signals={},
            call_ai=lambda *args, **kwargs: "",
            send_telegram=self.send_telegram,
        )
        self.assertEqual(self.telegram_calls, [])


if __name__ == "__main__":
    unittest.main()
