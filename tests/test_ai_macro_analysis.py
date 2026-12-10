import unittest

from ai.macro_analysis import analyze_macro_with_ai, build_macro_analysis_prompt


class _Logger:
    def __init__(self):
        self.warnings = []

    def warning(self, message):
        self.warnings.append(message)


class MacroAnalysisTests(unittest.TestCase):
    def test_prompt_uses_only_first_sixty_real_events_and_all_markets(self):
        events = [
            {"title": f"Event {index}", "description": "d" * 200, "source": "RSS"}
            for index in range(65)
        ]
        prompt = build_macro_analysis_prompt(events, ["EUR/USD", "GOLD"])
        self.assertIn("Event 0", prompt)
        self.assertIn("Event 59", prompt)
        self.assertNotIn("Event 60", prompt)
        self.assertIn("EUR/USD, GOLD", prompt)
        self.assertIn("d" * 160, prompt)
        self.assertNotIn("d" * 161, prompt)
        self.assertIn("Nie wymyślaj dodatkowych danych", prompt)
        self.assertIn('"?" jeśli nieznany', prompt)

    def test_empty_events_or_events_without_titles_skip_ai_call(self):
        logger = _Logger()
        calls = []
        call_ai = lambda *args, **kwargs: calls.append((args, kwargs))
        self.assertIsNone(analyze_macro_with_ai([], ["DAX"], call_ai, logger))
        self.assertIsNone(analyze_macro_with_ai([{"description": "no title"}], ["DAX"], call_ai, logger))
        self.assertEqual(calls, [])

    def test_valid_json_is_returned_and_macro_routing_is_preserved(self):
        logger = _Logger()
        expected = {
            "top5": [{"event": "CPI", "country": "US", "reasoning": "Wzrost inflacji"}],
            "market_impact": {"DAX": {"sentiment": 0.2, "impact": "medium"}},
            "summary": "Wpływ na rynki.",
        }
        calls = []

        def call_ai(*args, **kwargs):
            calls.append((args, kwargs))
            return '{"top5":[{"event":"CPI","country":"US","reasoning":"Wzrost inflacji"}],"market_impact":{"DAX":{"sentiment":0.2,"impact":"medium"}},"summary":"Wpływ na rynki."}'

        result = analyze_macro_with_ai(
            [{"title": "CPI", "description": "Inflation", "source": "TradingEconomics"}],
            ["DAX"],
            call_ai,
            logger,
        )
        self.assertEqual(result, expected)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][0], "Analityk makroekonomiczny rynków finansowych. Odpowiadaj tylko JSON, bazuj wyłącznie na podanych danych.")
        self.assertEqual(calls[0][1]["max_tokens"], 1200)
        self.assertEqual(calls[0][1]["operation"], "macro")
        self.assertIn("CPI", calls[0][0][1])

    def test_json_embedded_in_explanatory_text_is_parsed(self):
        logger = _Logger()
        result = analyze_macro_with_ai(
            [{"title": "ECB"}],
            ["EUR/USD"],
            lambda *args, **kwargs: 'Oto wynik: {"top5": [], "market_impact": {}, "summary": "Neutralnie"} koniec.',
            logger,
        )
        self.assertEqual(result, {"top5": [], "market_impact": {}, "summary": "Neutralnie"})

    def test_malformed_ai_json_returns_none_and_logs_warning(self):
        logger = _Logger()
        result = analyze_macro_with_ai(
            [{"title": "Payrolls"}],
            ["S&P500"],
            lambda *args, **kwargs: '{not-json}',
            logger,
        )
        self.assertIsNone(result)
        self.assertEqual(len(logger.warnings), 1)

    def test_missing_ai_response_returns_none_without_warning(self):
        logger = _Logger()
        result = analyze_macro_with_ai(
            [{"title": "BoE"}], ["GBP/USD"], lambda *args, **kwargs: None, logger
        )
        self.assertIsNone(result)
        self.assertEqual(logger.warnings, [])


if __name__ == "__main__":
    unittest.main()
