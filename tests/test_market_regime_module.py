import unittest
from unittest.mock import patch

import agent
from indicators import regime


class MarketRegimeModuleTests(unittest.TestCase):
    def test_agent_keeps_legacy_market_regime_entry_point(self):
        with patch.object(regime, "calculate_adx", return_value=30):
            self.assertEqual(agent.detect_market_regime([1], [1], [1]), ("TREND", 30))

    def test_market_regime_returns_unknown_when_adx_is_unavailable(self):
        with patch.object(regime, "calculate_adx", return_value=None):
            self.assertEqual(regime.detect_market_regime([1], [1], [1]), ("UNKNOWN", None))

    def test_market_regime_uses_inclusive_trend_threshold(self):
        with patch.object(regime, "calculate_adx", return_value=25):
            self.assertEqual(regime.detect_market_regime([1], [1], [1]), ("TREND", 25))

    def test_market_regime_uses_custom_threshold_without_changing_adx(self):
        with patch.object(regime, "calculate_adx", return_value=24):
            self.assertEqual(
                regime.detect_market_regime([1], [1], [1], trend_threshold=20),
                ("TREND", 24),
            )
            self.assertEqual(
                regime.detect_market_regime([1], [1], [1], trend_threshold=25),
                ("RANGE", 24),
            )


if __name__ == "__main__":
    unittest.main()
