import unittest

from ai.chart_notifications import format_chart_ai_alert_message


class ChartAINotificationTests(unittest.TestCase):
    def test_formats_reversal_and_continuation_alerts_without_changing_disclaimer(self):
        alerts = [
            ("DAX", {
                "prediction_30min": "up",
                "confidence": 0.875,
                "reversal_score": 72,
                "continuation_score": 28,
                "patterns_detected": ["młot", "doji", "objęcie"],
                "reasoning": "Możliwe odwrócenie trendu.",
            }, "reversal"),
            ("GOLD", {
                "prediction_30min": "down",
                "confidence": 0.6,
                "reversal_score": 35,
                "continuation_score": 81,
                "patterns_detected": [],
                "reasoning": "Kontynuacja spadków.",
            }, "continuation"),
        ]

        message = format_chart_ai_alert_message(alerts)

        self.assertIn("📈 *DAX* - ODWRÓCENIE (UP, pewność AI: 88%)", message)
        self.assertIn("📉 *GOLD* - KONTYNUACJA (DOWN, pewność AI: 60%)", message)
        self.assertIn("Formacje: młot, doji, objęcie", message)
        self.assertNotIn("Formacje:", message.split("*GOLD*")[1])
        self.assertIn("Score: reversal 72/100 | continuation 28/100", message)
        self.assertTrue(message.endswith(
            "_Score jest heurystycznym priorytetem analizy, nie prawdopodobieństwem ani samodzielnym sygnałem transakcyjnym._"
        ))

    def test_empty_alert_list_returns_only_disclaimer(self):
        self.assertEqual(
            format_chart_ai_alert_message([]),
            "_Score jest heurystycznym priorytetem analizy, nie prawdopodobieństwem ani samodzielnym sygnałem transakcyjnym._",
        )


if __name__ == "__main__":
    unittest.main()
