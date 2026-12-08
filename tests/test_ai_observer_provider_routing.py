import json
import tempfile
import unittest
from unittest.mock import patch
import requests

from api_usage import APIUsageMonitor
from provider_controls import RateLimitManager, TokenBudgetManager
from provider_router import ProviderRouter
from ai_observer import RoutedJSONEvaluator


class FakeResponse:
    def __init__(self, status, body, headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.text = json.dumps(body)

    def json(self):
        return self._body


class RoutedObserverEvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.usage = APIUsageMonitor(self.tmp.name + "/usage.json")
        self.router = ProviderRouter(RateLimitManager(self.usage), TokenBudgetManager(self.usage))
        self.evaluator = RoutedJSONEvaluator(
            api_keys={"mistral": "m-key", "groq": "g-key"},
            models={"mistral": "mistral-fixture", "groq": "groq-fixture"},
            router=self.router,
            usage_monitor=self.usage,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_observer_evaluator_falls_back_to_groq_after_mistral_429_and_records_usage(self):
        mistral = FakeResponse(429, {"message": "quota exceeded"}, {"Retry-After": "30"})
        groq = FakeResponse(200, {
            "model": "groq-fixture",
            "choices": [{"message": {"content": json.dumps({
                "decision": "SELECT", "score": 0.8, "confidence": 0.7,
                "reasoning": ["fixture"], "risk_flags": []
            })}}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60},
        })
        with patch("ai_observer.requests.post", side_effect=[mistral, groq]) as post:
            result = self.evaluator({"signal": {"signal_id": "s1"}})
        self.assertEqual(result["provider"], "groq")
        self.assertEqual(result["decision"], "SELECT")
        self.assertEqual(post.call_count, 2)
        daily = self.usage.snapshot()["providers"]["groq"]["daily"]
        operation = next(iter(daily.values()))["operations"]["ai_observer"]
        self.assertEqual(operation["total_tokens"], 60)

    def test_observer_evaluator_skips_mistral_when_rate_limit_manager_blocks_it(self):
        self.usage.record("mistral", 429, {"Retry-After": "30"})
        groq = FakeResponse(200, {
            "choices": [{"message": {"content": json.dumps({
                "decision": "ABSTAIN", "score": 0.2, "confidence": 0.4,
                "reasoning": [], "risk_flags": []
            })}}],
        })
        with patch("ai_observer.requests.post", return_value=groq) as post:
            result = self.evaluator({"signal": {"signal_id": "s2"}})
        self.assertEqual(result["provider"], "groq")
        self.assertIn("api.groq.com", post.call_args.args[0])


    def test_observer_evaluator_falls_back_after_network_timeout(self):
        groq = FakeResponse(200, {
            "choices": [{"message": {"content": json.dumps({
                "decision": "ABSTAIN", "score": 0.1, "confidence": 0.3,
                "reasoning": [], "risk_flags": []
            })}}],
        })
        with patch("ai_observer.requests.post", side_effect=[requests.Timeout("timeout"), groq]):
            result = self.evaluator({"signal": {"signal_id": "s4"}})
        self.assertEqual(result["provider"], "groq")
        daily = self.usage.snapshot()["providers"]["mistral"]["daily"]
        operation = next(iter(daily.values()))["operations"]["ai_observer"]
        self.assertEqual(operation["requests"], 1)

    def test_observer_evaluator_fails_closed_when_no_provider_key_is_available(self):
        evaluator = RoutedJSONEvaluator(
            api_keys={}, models={"mistral": "m", "groq": "g"},
            router=self.router, usage_monitor=self.usage,
        )
        with self.assertRaises(RuntimeError):
            evaluator({"signal": {"signal_id": "s3"}})


if __name__ == "__main__":
    unittest.main()
