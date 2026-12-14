import unittest

from strategies.current import passes_spread_cost_filters


class CurrentStrategySpreadFilterTests(unittest.TestCase):
    def test_accepts_stop_and_target_at_their_existing_spread_boundaries(self):
        self.assertTrue(passes_spread_cost_filters(4.0, 3.0, 1.0))

    def test_rejects_stop_below_existing_spread_multiple(self):
        self.assertFalse(passes_spread_cost_filters(3.99, 3.0, 1.0))

    def test_rejects_target_below_existing_spread_multiple(self):
        self.assertFalse(passes_spread_cost_filters(4.0, 2.99, 1.0))

    def test_rejects_missing_or_non_positive_spread(self):
        self.assertFalse(passes_spread_cost_filters(4.0, 3.0, None))
        self.assertFalse(passes_spread_cost_filters(4.0, 3.0, 0.0))
        self.assertFalse(passes_spread_cost_filters(4.0, 3.0, -0.1))


if __name__ == "__main__":
    unittest.main()
