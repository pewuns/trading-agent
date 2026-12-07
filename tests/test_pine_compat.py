import unittest

from pine_compat import BracketPosition, simulate_bracket_bar


class PineCompatibleExecutionTests(unittest.TestCase):
    def test_stop_wins_when_stop_and_target_are_both_inside_same_bar(self):
        position = BracketPosition(
            direction="LONG", entry=100.0, stop=95.0,
            target_1=105.0, target_2=110.0,
        )
        updated, fills = simulate_bracket_bar(position, high=106.0, low=94.0)
        self.assertEqual([(fill["reason"], fill["price"], fill["fraction"]) for fill in fills],
                         [("stop_loss", 95.0, 1.0)])
        self.assertEqual(updated.remaining_fraction, 0.0)

    def test_partial_target_moves_remaining_stop_to_break_even(self):
        position = BracketPosition(
            direction="LONG", entry=100.0, stop=95.0,
            target_1=105.0, target_2=110.0,
        )
        updated, fills = simulate_bracket_bar(position, high=106.0, low=100.0)
        self.assertEqual([(fill["reason"], fill["price"], fill["fraction"]) for fill in fills],
                         [("partial_take_profit", 105.0, 0.5)])
        self.assertTrue(updated.partial_taken)
        self.assertEqual(updated.stop, 100.0)
        self.assertEqual(updated.remaining_fraction, 0.5)

    def test_break_even_can_close_remainder_after_partial_target(self):
        position = BracketPosition(
            direction="LONG", entry=100.0, stop=100.0,
            target_1=105.0, target_2=110.0,
            remaining_fraction=0.5, partial_taken=True,
        )
        updated, fills = simulate_bracket_bar(position, high=106.0, low=99.0)
        self.assertEqual([(fill["reason"], fill["price"], fill["fraction"]) for fill in fills],
                         [("break_even", 100.0, 0.5)])
        self.assertEqual(updated.remaining_fraction, 0.0)

    def test_short_position_uses_mirrored_intrabar_levels(self):
        position = BracketPosition(
            direction="SHORT", entry=100.0, stop=105.0,
            target_1=95.0, target_2=90.0,
        )
        updated, fills = simulate_bracket_bar(position, high=106.0, low=94.0)
        self.assertEqual([(fill["reason"], fill["price"], fill["fraction"]) for fill in fills],
                         [("stop_loss", 105.0, 1.0)])
        self.assertEqual(updated.remaining_fraction, 0.0)

    def test_no_fill_when_bar_does_not_touch_any_exit(self):
        position = BracketPosition(
            direction="LONG", entry=100.0, stop=95.0,
            target_1=105.0, target_2=110.0,
        )
        updated, fills = simulate_bracket_bar(position, high=104.0, low=96.0)
        self.assertEqual(fills, [])
        self.assertEqual(updated, position)


if __name__ == "__main__":
    unittest.main()

    def test_pine_sma_rsi_uses_simple_averages_not_wilder_smoothing(self):
        from pine_compat import pine_sma_rsi
        values = pine_sma_rsi([10.0, 11.0, 12.0, 10.0], length=2)
        self.assertIsNone(values[1])
        self.assertEqual(values[2], 100.0)
        self.assertAlmostEqual(values[3], 50.0)

    def test_pine_sma_rsi_flat_series_returns_neutral(self):
        from pine_compat import pine_sma_rsi
        values = pine_sma_rsi([5.0, 5.0, 5.0], length=2)
        self.assertEqual(values[2], 50.0)

    def test_pine_mtf_trend_score_is_three_equal_votes(self):
        from pine_compat import pine_tf_trend_score
        score = pine_tf_trend_score(
            close=12.0, sma20=11.0, sma50=10.0,
        )
        self.assertEqual(score, 1.0)
