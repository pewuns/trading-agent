import unittest

from signals.lifecycle import evaluate_bar


class EvaluateBarTests(unittest.TestCase):
    def make_signal(self, direction="LONG"):
        return {
            "direction": direction,
            "entry": 100.0,
            "stop_loss": 98.5 if direction == "LONG" else 101.5,
            "take_profit": 102.5 if direction == "LONG" else 97.5,
        }

    def make_bar(self, *, open_price=100.0, high=101.0, low=99.0):
        return {"open": open_price, "high": high, "low": low}

    def test_long_stop_uses_adverse_gap_open(self):
        result = evaluate_bar(
            self.make_signal(), self.make_bar(open_price=97.0, high=100.0, low=96.0)
        )
        self.assertEqual(result["outcome"], "loss")
        self.assertEqual(result["exit_reason"], "stop_loss")
        self.assertEqual(result["exit_price"], 97.0)

    def test_short_stop_uses_adverse_gap_open(self):
        result = evaluate_bar(
            self.make_signal("SHORT"),
            self.make_bar(open_price=103.0, high=104.0, low=99.0),
        )
        self.assertEqual(result["outcome"], "loss")
        self.assertEqual(result["exit_price"], 103.0)

    def test_long_and_short_targets_fill_at_target(self):
        long_result = evaluate_bar(
            self.make_signal(), self.make_bar(high=103.0, low=99.5)
        )
        short_result = evaluate_bar(
            self.make_signal("SHORT"), self.make_bar(high=100.5, low=97.0)
        )
        self.assertEqual(long_result["outcome"], "win")
        self.assertEqual(long_result["exit_price"], 102.5)
        self.assertEqual(short_result["outcome"], "win")
        self.assertEqual(short_result["exit_price"], 97.5)

    def test_stop_wins_when_same_bar_touches_both_levels(self):
        result = evaluate_bar(
            self.make_signal(), self.make_bar(high=103.0, low=98.0)
        )
        self.assertEqual(result["outcome"], "loss")
        self.assertEqual(result["exit_reason"], "stop_loss")

    def test_bar_without_barrier_hit_has_no_outcome_or_exit_price(self):
        result = evaluate_bar(
            self.make_signal(), self.make_bar(high=101.0, low=99.0)
        )
        self.assertIsNone(result["outcome"])
        self.assertIsNone(result["exit_price"])
        self.assertFalse(result["hit_sl"])
        self.assertFalse(result["hit_tp"])


if __name__ == "__main__":
    unittest.main()
