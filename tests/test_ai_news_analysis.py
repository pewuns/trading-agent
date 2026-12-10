import json
import unittest

from ai.news_analysis import analyze_news_with_ai


class _Logger:
    def __init__(self):
        self.warnings = []

    def warning(self, message):
        self.warnings.append(message)


class NewsAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.logger = _Logger()
        self.calls = []

    def call_ai(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return json.dumps({
            "sentiment": 0.7,
            "impact": "high",
            "direction": "up",
            "reasoning": "Wzrost popytu",
        })

    def test_empty_articles_return_neutral_without_ai_call(self):
        result = analyze_news_with_ai(
            [], "DAX", "memory", call_ai=self.call_ai, logger=self.logger,
        )
        self.assertEqual(result, {
            "sentiment": 0, "impact": "low",
            "direction": "neutral", "reasoning": "Brak newsów",
        })
        self.assertEqual(self.calls, [])

    def test_prompt_uses_market_memory_and_only_first_fifteen_titles(self):
        articles = [{"title": f"Headline {index}"} for index in range(20)]
        result = analyze_news_with_ai(
            articles, "DAX", "Remember prior event",
            call_ai=self.call_ai, logger=self.logger,
        )
        args, kwargs = self.calls[0]
        self.assertEqual(args[0], "Analityk rynkowy. Odpowiadaj tylko JSON.")
        self.assertIn("wpływu newsów na DAX", args[1])
        self.assertIn("Remember prior event", args[1])
        self.assertIn("Headline 14", args[1])
        self.assertNotIn("Headline 15", args[1])
        self.assertEqual(kwargs, {"max_tokens": 400, "operation": "news"})
        self.assertEqual(result["direction"], "up")

    def test_json_embedded_in_explanatory_text_is_parsed(self):
        result = analyze_news_with_ai(
            [{"title": "headline"}], "GOLD", "",
            call_ai=lambda *args, **kwargs: (
                "Wynik: {\"sentiment\": -0.2, \"impact\": \"medium\", "
                "\"direction\": \"down\", \"reasoning\": \"Spadek\"}."
            ),
            logger=self.logger,
        )
        self.assertEqual(result["sentiment"], -0.2)
        self.assertEqual(result["direction"], "down")

    def test_invalid_json_returns_neutral_and_logs_warning(self):
        result = analyze_news_with_ai(
            [{"title": "headline"}], "DAX", "",
            call_ai=lambda *args, **kwargs: "{invalid json}",
            logger=self.logger,
        )
        self.assertEqual(result, {
            "sentiment": 0, "impact": "low",
            "direction": "neutral", "reasoning": "",
        })
        self.assertEqual(len(self.logger.warnings), 1)
        self.assertIn("Nie udało się sparsować JSON", self.logger.warnings[0])

    def test_missing_ai_response_returns_neutral_without_warning(self):
        result = analyze_news_with_ai(
            [{"title": "headline"}], "DAX", "",
            call_ai=lambda *args, **kwargs: None,
            logger=self.logger,
        )
        self.assertEqual(result["impact"], "low")
        self.assertEqual(self.logger.warnings, [])


if __name__ == "__main__":
    unittest.main()
