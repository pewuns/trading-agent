import unittest

import agent
from scoring import determine_trend


class ScoringTrendTests(unittest.TestCase):
    def test_agent_preserves_compatibility_export(self):
        self.assertIs(agent.determine_trend, determine_trend)

    def test_classifies_up_when_at_least_two_conditions_are_bullish(self):
        self.assertEqual(determine_trend({"price": 110, "sma20": 100, "sma50": 90}), "UP")
        self.assertEqual(determine_trend({"price": 95, "sma20": 100, "sma50": 90}), "UP")

    def test_classifies_down_when_no_conditions_are_bullish(self):
        self.assertEqual(determine_trend({"price": 80, "sma20": 100, "sma50": 110}), "DOWN")

    def test_classifies_sideways_when_exactly_one_condition_is_bullish(self):
        self.assertEqual(determine_trend({"price": 95, "sma20": 90, "sma50": 100}), "SIDEWAYS")

    def test_missing_or_zero_values_keep_legacy_falsy_semantics(self):
        self.assertEqual(determine_trend({"price": 0, "sma20": 0, "sma50": 0}), "DOWN")
        self.assertEqual(determine_trend({"price": 110, "sma20": None, "sma50": 100}), "SIDEWAYS")


if __name__ == "__main__":
    unittest.main()
