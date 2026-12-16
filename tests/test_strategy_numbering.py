"""Stable chronological strategy-numbering contract tests."""

import unittest

from strategies.strategy_01_current import CurrentStrategy
from strategies.strategy_01_legacy_current import LegacyCurrentStrategy
from strategies.strategy_02_trend_pullback import TrendPullbackStrategy
from strategies.strategy_03_mean_reversion_trend import MeanReversionTrendM15Strategy


class StrategyNumberingTests(unittest.TestCase):
    def test_strategy_numbers_follow_first_introduction_order(self):
        self.assertEqual(CurrentStrategy.strategy_number, 1)
        self.assertEqual(LegacyCurrentStrategy.strategy_number, 1)
        self.assertEqual(TrendPullbackStrategy.strategy_number, 2)
        self.assertEqual(MeanReversionTrendM15Strategy.strategy_number, 3)

    def test_technical_ids_remain_backward_compatible(self):
        self.assertEqual(CurrentStrategy.strategy_id, "current_mtf_v1")
        self.assertEqual(TrendPullbackStrategy.strategy_id, "trend_pullback_v1")
        self.assertEqual(
            MeanReversionTrendM15Strategy.strategy_id,
            "mean_reversion_trend_m15_v1",
        )
        self.assertEqual(
            LegacyCurrentStrategy.strategy_id,
            "current_available_inputs_proxy_v1",
        )


if __name__ == "__main__":
    unittest.main()
