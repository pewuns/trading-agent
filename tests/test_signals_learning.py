import unittest

from signals.learning import derive_learning_target


class LearningTargetTests(unittest.TestCase):
    def test_maps_net_r_to_market_direction_for_long_and_short(self):
        cases = [
            ("LONG", 0.5, (True, 0.5)),
            ("LONG", -0.5, (False, 0.5)),
            ("SHORT", 0.5, (False, 0.5)),
            ("SHORT", -0.5, (True, 0.5)),
        ]
        for direction, net_r, expected in cases:
            with self.subTest(direction=direction, net_r=net_r):
                self.assertEqual(derive_learning_target(direction, net_r), expected)

    def test_ignores_zero_and_neutral_outcomes(self):
        for net_r in (0.0, 0.09, -0.09):
            with self.subTest(net_r=net_r):
                self.assertIsNone(derive_learning_target("LONG", net_r))

    def test_rejects_unknown_direction(self):
        for direction in ("BUY", "SELL", None, ""):
            with self.subTest(direction=direction):
                self.assertIsNone(derive_learning_target(direction, 1.0))

    def test_rejects_non_finite_or_non_numeric_r(self):
        invalid_values = (None, True, False, float("nan"), float("inf"),
                          -float("inf"), "1.0")
        for net_r in invalid_values:
            with self.subTest(net_r=net_r):
                self.assertIsNone(derive_learning_target("LONG", net_r))

    def test_caps_sample_weight_at_one(self):
        self.assertEqual(derive_learning_target("LONG", 2.75), (True, 1.0))

    def test_respects_custom_minimum_and_allows_boundary(self):
        self.assertEqual(
            derive_learning_target("SHORT", 0.2, min_abs_r=0.2), (False, 0.2)
        )
        self.assertIsNone(
            derive_learning_target("SHORT", 0.19, min_abs_r=0.2)
        )

    def test_rejects_invalid_minimum(self):
        invalid_values = (-0.1, float("nan"), float("inf"), True, "0.1")
        for minimum in invalid_values:
            with self.subTest(minimum=minimum):
                self.assertIsNone(
                    derive_learning_target("LONG", 0.5, min_abs_r=minimum)
                )


if __name__ == "__main__":
    unittest.main()
