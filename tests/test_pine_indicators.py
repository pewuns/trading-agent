import unittest

from pine_indicators import (
    pine_atr, pine_bollinger_bands, pine_ema, pine_rma,
    pine_sma, pine_stochastic, pine_true_range, pine_rsi, pine_dmi_adx,
)


class PineIndicatorCompatibilityTests(unittest.TestCase):
    def test_sma_emits_na_until_full_window(self):
        self.assertEqual(pine_sma([1, 2, 3, 4], 3), [None, None, 2.0, 3.0])

    def test_ema_seeds_from_first_observation_and_is_recursive(self):
        values = pine_ema([10, 12, 14], 2)
        self.assertEqual(values[0], 10.0)
        self.assertAlmostEqual(values[1], 11.333333333333334)
        self.assertAlmostEqual(values[2], 13.11111111111111)

    def test_rma_seeds_with_sma_of_first_full_window(self):
        values = pine_rma([1, 2, 3, 4], 3)
        self.assertEqual(values[:2], [None, None])
        self.assertEqual(values[2], 2.0)
        self.assertAlmostEqual(values[3], 8.0 / 3.0)

    def test_true_range_uses_high_low_on_first_bar_and_previous_close_after(self):
        values = pine_true_range(
            high=[10, 12, 11], low=[8, 9, 7], close=[9, 10, 8]
        )
        self.assertEqual(values, [2.0, 3.0, 4.0])

    def test_atr_uses_rma_of_true_range(self):
        values = pine_atr(
            high=[10, 12, 11, 12], low=[8, 9, 7, 9],
            close=[9, 10, 8, 11], length=3
        )
        self.assertEqual(values[:2], [None, None])
        self.assertEqual(values[2], 3.0)
        self.assertAlmostEqual(values[3], 10.0 / 3.0)

    def test_bollinger_bands_use_population_standard_deviation(self):
        middle, upper, lower = pine_bollinger_bands([1, 2, 3], 3, 2)
        self.assertIsNone(middle[1])
        self.assertEqual(middle[2], 2.0)
        self.assertAlmostEqual(upper[2], 2.0 + 2 * (2.0 / 3.0) ** 0.5)
        self.assertAlmostEqual(lower[2], 2.0 - 2 * (2.0 / 3.0) ** 0.5)

    def test_stochastic_uses_rolling_high_low_and_returns_percent(self):
        values = pine_stochastic(
            high=[10, 12, 13], low=[8, 9, 10], close=[9, 11, 12], length=2
        )
        self.assertIsNone(values[0])
        self.assertAlmostEqual(values[1], 75.0)
        self.assertAlmostEqual(values[2], 75.0)

    def test_stochastic_flat_range_is_neutral(self):
        values = pine_stochastic(
            high=[5, 5], low=[5, 5], close=[5, 5], length=2
        )
        self.assertEqual(values[1], 50.0)

    def test_rsi_uses_wilder_rma_smoothing(self):
        values = pine_rsi([10, 11, 12, 10], length=2)
        self.assertIsNone(values[1])
        self.assertEqual(values[2], 100.0)
        self.assertAlmostEqual(values[3], 100.0 / 3.0)

    def test_dmi_adx_returns_plus_di_minus_di_and_adx_series(self):
        plus_di, minus_di, adx = pine_dmi_adx(
            high=[10, 12, 13, 12, 14, 15],
            low=[8, 9, 10, 9, 11, 12],
            close=[9, 11, 12, 10, 13, 14],
            di_length=2, adx_smoothing=2,
        )
        self.assertEqual(len(plus_di), 6)
        self.assertEqual(len(minus_di), 6)
        self.assertEqual(len(adx), 6)
        self.assertIsNotNone(plus_di[1])
        self.assertIsNotNone(minus_di[1])
        self.assertTrue(0 <= adx[-1] <= 100)

    def test_invalid_lengths_and_mismatched_ohlc_are_rejected(self):
        with self.assertRaises(ValueError):
            pine_sma([1, 2], 0)
        with self.assertRaises(ValueError):
            pine_true_range(high=[1], low=[1, 2], close=[1])


if __name__ == "__main__":
    unittest.main()
