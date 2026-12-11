"""Contract tests for the extracted HTTP retry helpers."""

import importlib.util
import unittest


class HttpRetryExtractionContractTests(unittest.TestCase):
    def test_http_retry_module_is_extracted(self):
        self.assertIsNotNone(importlib.util.find_spec("data.http"))


if __name__ == "__main__":
    unittest.main()
