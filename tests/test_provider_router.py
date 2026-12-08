import unittest

from provider_router import ProviderRouter


class FakeRateLimits:
    def __init__(self, blocked=None):
        self.blocked = set(blocked or [])

    def can_request(self, provider):
        return provider not in self.blocked


class FakeTokenBudget:
    def __init__(self, blocked=None):
        self.blocked = set(blocked or [])

    def can_request(self, provider, messages, max_tokens):
        return provider not in self.blocked


class ProviderRouterTests(unittest.TestCase):
    def setUp(self):
        self.rate = FakeRateLimits()
        self.tokens = FakeTokenBudget()
        self.router = ProviderRouter(self.rate, self.tokens)

    def test_default_text_route_preserves_mistral_primary_and_groq_fallback(self):
        routes = self.router.candidates("news", vision=False, messages=[], max_tokens=300)
        self.assertEqual([item["provider"] for item in routes], ["mistral", "groq"])

    def test_default_vision_route_preserves_mistral_primary_and_groq_fallback(self):
        routes = self.router.candidates("vision", vision=True, messages=[], max_tokens=300)
        self.assertEqual([item["provider"] for item in routes], ["mistral", "groq"])
        self.assertTrue(all(item["capability"] == "vision" for item in routes))

    def test_router_skips_provider_when_request_limit_is_unavailable(self):
        self.rate.blocked.add("mistral")
        routes = self.router.candidates("macro", vision=False, messages=[], max_tokens=300)
        self.assertEqual([item["provider"] for item in routes], ["groq"])

    def test_router_skips_provider_when_token_budget_is_insufficient(self):
        self.tokens.blocked.add("mistral")
        routes = self.router.candidates("news", vision=False, messages=[], max_tokens=300)
        self.assertEqual([item["provider"] for item in routes], ["groq"])

    def test_router_returns_no_candidates_when_all_providers_are_blocked(self):
        self.rate.blocked.update({"mistral", "groq"})
        routes = self.router.candidates("news", vision=False, messages=[], max_tokens=300)
        self.assertEqual(routes, [])

    def test_operation_policy_can_be_overridden_without_changing_other_operations(self):
        router = ProviderRouter(
            self.rate, self.tokens,
            operation_order={"news": ["groq", "mistral"]},
        )
        news = router.candidates("news", vision=False, messages=[], max_tokens=300)
        macro = router.candidates("macro", vision=False, messages=[], max_tokens=300)
        self.assertEqual([item["provider"] for item in news], ["groq", "mistral"])
        self.assertEqual([item["provider"] for item in macro], ["mistral", "groq"])


if __name__ == "__main__":
    unittest.main()
