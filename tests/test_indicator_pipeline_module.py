import unittest

import agent
from indicators import technical


class IndicatorPipelineModuleTests(unittest.TestCase):
    def test_agent_preserves_compatibility_exports_for_pipeline_functions(self):
        for name in (
            "calculate_base_indicators",
            "calculate_support_resistance",
            "calculate_full_indicators",
        ):
            with self.subTest(name=name):
                self.assertIs(getattr(agent, name), getattr(technical, name))

    def test_base_indicator_pipeline_retains_existing_output_contract(self):
        prices = [100.0 + index for index in range(25)]
        data = {
            "prices": prices,
            "highs": [value + 1 for value in prices],
            "lows": [value - 1 for value in prices],
            "opens": [value - 0.25 for value in prices],
            "volumes": [100] * len(prices),
        }
        result = technical.calculate_base_indicators(data)
        self.assertEqual(result["price"], prices[-1])
        self.assertIn("ema20", result)
        self.assertIn("ema50", result)
        self.assertIn("macd_histogram", result)
        self.assertEqual(result["avg_volume"], 100)


if __name__ == "__main__":
    unittest.main()
