import unittest

from data.fetchers import fetch_price_with_fallback


class PriceFetcherRoutingTests(unittest.TestCase):
    def setUp(self):
        self.errors = []

    def log_error(self, *args):
        self.errors.append(args)

    def test_crypto_prefers_cryptocompare_then_yahoo(self):
        calls = []
        def crypto(*args):
            calls.append("crypto")
            return None
        def yahoo(*args):
            calls.append("yahoo")
            return {"prices": [1]}
        result = fetch_price_with_fallback(
            "BITCOIN", "BTC-USD", "15m", "5d",
            {"BITCOIN": "BTC"}, {}, crypto, lambda *a: None, yahoo, self.log_error,
        )
        self.assertEqual(result, ({"prices": [1]}, "yahoo"))
        self.assertEqual(calls, ["crypto", "yahoo"])
        self.assertEqual(self.errors, [])

    def test_forex_prefers_twelvedata_then_yahoo(self):
        calls = []
        def twelve(*args):
            calls.append("twelvedata")
            return None
        def yahoo(*args):
            calls.append("yahoo")
            return {"prices": [2]}
        result = fetch_price_with_fallback(
            "EUR/USD", "EURUSD=X", "15m", "5d",
            {}, {"EUR/USD": "EUR/USD"}, lambda *a: None, twelve, yahoo, self.log_error,
        )
        self.assertEqual(result, ({"prices": [2]}, "yahoo"))
        self.assertEqual(calls, ["twelvedata", "yahoo"])

    def test_non_special_market_uses_only_yahoo(self):
        calls = []
        def forbidden(*args):
            calls.append("special")
            raise AssertionError("specialized provider must not be used")
        def yahoo(*args):
            return {"prices": [3]}
        result = fetch_price_with_fallback(
            "S&P500", "^GSPC", "1d", "5d", {}, {},
            forbidden, forbidden, yahoo, self.log_error,
        )
        self.assertEqual(result, ({"prices": [3]}, "yahoo"))
        self.assertEqual(calls, [])

    def test_all_provider_failures_log_market_specific_error(self):
        result = fetch_price_with_fallback(
            "BITCOIN", "BTC-USD", "15m", "5d",
            {"BITCOIN": "BTC"}, {}, lambda *a: None,
            lambda *a: None, lambda *a: None, self.log_error,
        )
        self.assertEqual(result, (None, None))
        self.assertEqual(self.errors[-1][0], "all_sources")
        self.assertIn("CryptoCompare", self.errors[-1][-1])


if __name__ == "__main__":
    unittest.main()
