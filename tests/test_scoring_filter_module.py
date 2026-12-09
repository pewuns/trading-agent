import unittest

import agent
from scoring import filters


class ScoringFilterModuleTests(unittest.TestCase):
    def test_agent_preserves_compatibility_exports(self):
        self.assertIs(agent.check_extreme_volatility, filters.check_extreme_volatility)
        self.assertIs(agent.check_liquidity, filters.check_liquidity)

    def test_extreme_volatility_keeps_market_specific_limits(self):
        self.assertTrue(filters.check_extreme_volatility(1.5, "forex"))
        self.assertFalse(filters.check_extreme_volatility(1.5001, "forex"))
        self.assertTrue(filters.check_extreme_volatility(3.0, "index"))
        self.assertFalse(filters.check_extreme_volatility(3.01, "index"))
        self.assertTrue(filters.check_extreme_volatility(8.0, "crypto"))
        self.assertTrue(filters.check_extreme_volatility(3.0, "unknown"))

    def test_zero_reported_volume_remains_non_blocking(self):
        for market_type in ("forex", "index", "commodity", "crypto", "stock", "unknown"):
            with self.subTest(market_type=market_type):
                self.assertTrue(filters.check_liquidity(0, market_type))

    def test_liquidity_thresholds_keep_existing_boundaries(self):
        self.assertTrue(filters.check_liquidity(1_000_000, "forex"))
        self.assertFalse(filters.check_liquidity(999_999, "forex"))
        self.assertTrue(filters.check_liquidity(100_000, "index"))
        self.assertFalse(filters.check_liquidity(99_999, "index"))
        self.assertTrue(filters.check_liquidity(1_000, "commodity"))
        self.assertFalse(filters.check_liquidity(999, "commodity"))
        self.assertTrue(filters.check_liquidity(100, "crypto"))
        self.assertFalse(filters.check_liquidity(99, "crypto"))
        self.assertTrue(filters.check_liquidity(200_000, "stock"))
        self.assertFalse(filters.check_liquidity(199_999, "stock"))
        self.assertTrue(filters.check_liquidity(100_000, "unknown"))
        self.assertFalse(filters.check_liquidity(99_999, "unknown"))


if __name__ == "__main__":
    unittest.main()
