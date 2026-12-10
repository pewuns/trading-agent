import tempfile
import unittest

from api_usage import APIUsageMonitor
from data.rate_limits import RateLimitManager, TokenBudgetManager
from provider_controls import RateLimitManager as LegacyRateLimitManager, TokenBudgetManager as LegacyTokenBudgetManager


class ProviderControlTests(unittest.TestCase):
    def test_legacy_imports_remain_compatible(self):
        from data.rate_limits import RateLimitManager, TokenBudgetManager
        self.assertIs(LegacyRateLimitManager, RateLimitManager)
        self.assertIs(LegacyTokenBudgetManager, TokenBudgetManager)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.monitor = APIUsageMonitor(self.tmp.name + "/usage.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_rate_limit_manager_blocks_provider_after_429(self):
        self.monitor.record("mistral", 429, {"Retry-After": "45"})
        manager = RateLimitManager(self.monitor)
        self.assertFalse(manager.can_request("mistral"))

    def test_rate_limit_manager_respects_zero_remaining_request_header(self):
        self.monitor.record("groq", 200, {
            "x-ratelimit-remaining-req-minute": "0",
            "x-ratelimit-limit-req-minute": "1000",
        })
        self.assertFalse(RateLimitManager(self.monitor).can_request("groq"))

    def test_rate_limit_manager_allows_provider_when_headers_have_capacity(self):
        self.monitor.record("groq", 200, {
            "x-ratelimit-remaining-req-minute": "12",
            "x-ratelimit-remaining-tokens-minute": "8000",
        })
        self.assertTrue(RateLimitManager(self.monitor).can_request("groq"))

    def test_token_estimate_accounts_for_text_images_and_output_reservation(self):
        manager = TokenBudgetManager(self.monitor)
        estimate = manager.estimate_request_tokens([
            {"role": "user", "content": "a" * 4000},
            {"role": "user", "content": [
                {"type": "text", "text": "inspect"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ]},
        ], max_tokens=500)
        self.assertGreaterEqual(estimate, 5500)

    def test_token_budget_blocks_when_remaining_tokens_below_reservation(self):
        self.monitor.record("groq", 200, {
            "x-ratelimit-remaining-tokens-minute": "100",
        })
        manager = TokenBudgetManager(self.monitor)
        self.assertFalse(manager.can_request("groq", [{"role": "user", "content": "x" * 400}], 200))

    def test_token_budget_does_not_invent_limit_when_provider_sends_no_quota_headers(self):
        manager = TokenBudgetManager(self.monitor)
        self.assertTrue(manager.can_request("mistral", [{"role": "user", "content": "short"}], 100))


if __name__ == "__main__":
    unittest.main()
