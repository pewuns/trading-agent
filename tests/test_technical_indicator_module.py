import unittest

import agent
from indicators import technical


class TechnicalIndicatorModuleTests(unittest.TestCase):
    def test_agent_keeps_legacy_exports_for_extracted_indicator_functions(self):
        names = (
            "estimate_bar_range_volatility_proxy",
            "calculate_vwap",
            "detect_candlestick_patterns",
            "patterns_directional_bias",
            "calculate_order_flow",
            "calculate_volume_profile",
            "calculate_adx",
        )
        for name in names:
            with self.subTest(name=name):
                self.assertIs(getattr(agent, name), getattr(technical, name))

    def test_extracted_indicator_functions_preserve_representative_outputs(self):
        self.assertAlmostEqual(
            technical.calculate_vwap([10.0, 20.0], [1.0, 3.0]), 17.5
        )
        order_flow = technical.calculate_order_flow([10.0, 11.0, 9.0], [0, 4, 2])
        self.assertEqual(order_flow["delta"], 2)
        self.assertAlmostEqual(order_flow["delta_percent"], 100 / 3)
        self.assertIsNone(
            technical.estimate_bar_range_volatility_proxy([2], [1], [1])
        )
        self.assertEqual(
            technical.patterns_directional_bias(["MŁOT (byczy)"]), "bull"
        )


if __name__ == "__main__":
    unittest.main()
