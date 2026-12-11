"""Contract and behavior tests for extracted HTTP retry helpers."""

import importlib.util
import logging
import re
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

import agent
from data.http import http_get_with_retry, http_post_with_retry


class HttpRetryExtractionContractTests(unittest.TestCase):
    def make_runtime(self):
        usage = Mock()
        usage.is_blocked.return_value = False
        return SimpleNamespace(
            requests=requests,
            API_USAGE=usage,
            RATE_LIMIT_MANAGER=Mock(can_request=Mock(return_value=True)),
            TOKEN_BUDGET_MANAGER=Mock(can_request=Mock(return_value=True)),
            logger=Mock(),
            time=SimpleNamespace(sleep=Mock(), monotonic=Mock(side_effect=[1.0, 1.02])),
            re=re,
        )

    def test_http_retry_module_is_extracted(self):
        self.assertIsNotNone(importlib.util.find_spec("data.http"))

    def test_get_success_preserves_response_and_error_contract(self):
        runtime = self.make_runtime()
        response = Mock(status_code=200)
        with patch.object(runtime.requests, "get", return_value=response) as get_request:
            result = http_get_with_retry("https://example.test/data", runtime=runtime)
        self.assertEqual(result, (response, None))
        get_request.assert_called_once()

    def test_get_rate_limit_is_not_retried(self):
        runtime = self.make_runtime()
        response = Mock(status_code=429, headers={"Retry-After": "5"}, text="limited")
        with patch.object(runtime.requests, "get", return_value=response) as get_request:
            result = http_get_with_retry(
                "https://api.groq.com/data", retries=3, runtime=runtime
            )
        self.assertEqual(result, (None, "HTTP 429: limited"))
        get_request.assert_called_once()
        runtime.time.sleep.assert_not_called()
        runtime.API_USAGE.record.assert_called_once()

    def test_post_permanent_client_error_is_not_retried(self):
        runtime = self.make_runtime()
        response = Mock(status_code=404)
        response.json.return_value = {"error": {"code": "model_not_found"}}
        url = "https://api.telegram.org/botsecret-token/sendMessage"
        with patch.object(runtime.requests, "post", return_value=response) as post_request:
            result = http_post_with_retry(url, retries=3, runtime=runtime)
        self.assertIsNone(result)
        post_request.assert_called_once()
        self.assertIn("[REDACTED]", runtime.logger.error.call_args.args[0])

    def test_agent_adapter_resolves_runtime_dependencies_dynamically(self):
        response = Mock(status_code=200)
        with patch.object(agent.requests, "get", return_value=response) as get_request:
            result = agent.http_get_with_retry("https://example.test/data")
        self.assertEqual(result, (response, None))
        get_request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
