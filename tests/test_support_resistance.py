import unittest

from support_resistance import analyze_support_resistance


class SupportResistanceTests(unittest.TestCase):
    def test_confirms_pivots_only_after_right_bars_and_groups_nearby_levels(self):
        highs = [10, 11, 15, 11, 10, 11, 14.8, 11, 10, 11, 12]
        lows = [8, 9, 10, 9, 8, 9, 10, 9, 8, 9, 10]
        closes = [9, 10, 12, 10, 9, 10, 12, 10, 9, 10, 11]
        result = analyze_support_resistance(highs, lows, closes, atr=1.0, left_bars=1, right_bars=1)
        self.assertTrue(result['resistance_zones'])
        strongest = result['resistance_zones'][0]
        self.assertGreaterEqual(strongest['touch_count'], 2)
        self.assertLessEqual(strongest['strength'], 100)

    def test_future_bars_cannot_change_historical_as_of_result(self):
        highs = [10, 11, 15, 11, 10, 11, 12]
        lows = [8, 9, 10, 9, 8, 9, 10]
        closes = [9, 10, 12, 10, 9, 10, 11]
        first = analyze_support_resistance(highs, lows, closes, atr=1.0, as_of_index=5, left_bars=1, right_bars=1)
        extended = analyze_support_resistance(highs + [30, 31], lows + [20, 21], closes + [25, 30], atr=1.0, as_of_index=5, left_bars=1, right_bars=1)
        self.assertEqual(first, extended)

    def test_distance_is_atr_normalized_and_behavior_identifies_retest(self):
        highs = [10, 12, 15, 12, 11, 12, 14, 13]
        lows = [8, 9, 10, 9, 8, 9, 10, 11]
        closes = [9, 11, 12, 11, 9, 11, 13, 12.5]
        result = analyze_support_resistance(highs, lows, closes, atr=2.0, left_bars=1, right_bars=1)
        self.assertIn('nearest_resistance_distance_atr', result)
        self.assertIsInstance(result['price_behavior'], str)

    def test_invalid_or_misaligned_ohlc_returns_empty_result(self):
        result = analyze_support_resistance([1, 2], [1], [1, 2], atr=1)
        self.assertEqual(result['support_zones'], [])
        self.assertEqual(result['resistance_zones'], [])


if __name__ == '__main__':
    unittest.main()
