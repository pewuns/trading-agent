import unittest

from ai.chart_analysis import analyze_charts_with_ai


class _Logger:
    def __init__(self):
        self.warnings = []

    def warning(self, message):
        self.warnings.append(message)


class ChartAnalysisTests(unittest.TestCase):
    def test_missing_rendered_charts_skips_vision_provider(self):
        calls = []
        result = analyze_charts_with_ai(
            "DAX",
            {}, {}, {},
            lambda data, title: None,
            lambda *args, **kwargs: calls.append((args, kwargs)),
            _Logger(),
        )
        self.assertIsNone(result)
        self.assertEqual(calls, [])

    def test_prompt_and_provider_contract_include_available_timeframes(self):
        logger = _Logger()
        render_calls = []
        provider_calls = []
        images_by_title = {
            "DAX - 15 minut": "img-15m",
            "DAX - 1 godzina": None,
            "DAX - 1 dzień": "img-1d",
        }

        def render(data, title):
            render_calls.append((data, title))
            return images_by_title[title]

        expected = {
            "trend_15m": "up",
            "trend_1h": "neutral",
            "trend_1d": "down",
            "patterns_detected": ["młot"],
            "reversal_expected": True,
            "continuation_expected": False,
            "prediction_30min": "up",
            "reversal_score": 100.0,
            "continuation_score": 0.0,
            "confidence": 1.0,
            "reasoning": "Odwrócenie trendu.",
        }

        def call_vision(*args, **kwargs):
            provider_calls.append((args, kwargs))
            return (
                '{"trend_15m":"up","trend_1h":"neutral","trend_1d":"down",'
                '"patterns_detected":["młot"],"reversal_expected":true,'
                '"continuation_expected":false,"prediction_30min":"up",'
                '"reversal_score":150,"continuation_score":-5,'
                '"confidence":2,"reasoning":"Odwrócenie trendu."}'
            )

        result = analyze_charts_with_ai(
            "DAX",
            {"prices": [1]},
            {"prices": [2]},
            {"prices": [3]},
            render,
            call_vision,
            logger,
        )
        self.assertEqual(result, expected)
        self.assertEqual(
            [title for _, title in render_calls],
            ["DAX - 15 minut", "DAX - 1 godzina", "DAX - 1 dzień"],
        )
        self.assertEqual(provider_calls[0][0][2], "Przeanalizuj załączone wykresy świecowe rynku DAX")
        self.assertEqual(provider_calls[0][0][3], "img-15m")
        self.assertEqual(provider_calls[0][0][4], "img-1d")
        self.assertEqual(provider_calls[0][1]["max_tokens"], 1000)
        self.assertEqual(provider_calls[0][1]["operation"], "vision")

    def test_json_embedded_in_explanatory_text_is_parsed(self):
        result = analyze_charts_with_ai(
            "GOLD",
            {}, {}, {},
            lambda data, title: "image",
            lambda *args, **kwargs: 'Wynik: {"confidence":0.5,"reversal_score":40,"continuation_score":60} koniec',
            _Logger(),
        )
        self.assertEqual(result["confidence"], 0.5)
        self.assertEqual(result["reversal_score"], 40.0)
        self.assertEqual(result["continuation_score"], 60.0)

    def test_invalid_json_returns_none_and_logs_market_context(self):
        logger = _Logger()
        result = analyze_charts_with_ai(
            "EUR/USD",
            {}, {}, {},
            lambda data, title: "image",
            lambda *args, **kwargs: "{not-json}",
            logger,
        )
        self.assertIsNone(result)
        self.assertEqual(len(logger.warnings), 1)
        self.assertIn("EUR/USD", logger.warnings[0])

    def test_empty_provider_response_returns_none_without_warning(self):
        logger = _Logger()
        result = analyze_charts_with_ai(
            "BITCOIN",
            {}, {}, {},
            lambda data, title: "image",
            lambda *args, **kwargs: None,
            logger,
        )
        self.assertIsNone(result)
        self.assertEqual(logger.warnings, [])


if __name__ == "__main__":
    unittest.main()
