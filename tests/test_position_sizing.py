import unittest
from unittest.mock import Mock

import agent


class MarketSpecificKellySizingTests(unittest.TestCase):
    def test_kelly_uses_market_specific_performance_history(self):
        performance = Mock()
        performance.get_stats.return_value = (0.6, 2.0, 1.0)

        size, risk_amount, method = agent.calculate_position_size_kelly(
            confidence=0.9,
            performance_stats=performance,
            entry=100.0,
            stop_loss=98.0,
            market="BITCOIN",
        )

        performance.get_stats.assert_called_once_with(market="BITCOIN")
        self.assertAlmostEqual(risk_amount, 180.0)
        self.assertAlmostEqual(size, 90.0)
        self.assertEqual(method, "fractional_kelly")


if __name__ == "__main__":
    unittest.main()
