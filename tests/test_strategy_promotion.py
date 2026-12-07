import unittest

from strategy_promotion import evaluate_challenger_promotion


def fold(number, incumbent=0.05, challenger=0.12, trades=10,
         incumbent_dd=5.0, challenger_dd=5.5):
    start = number * 100
    return {
        "fold": number,
        "oos_start": start,
        "oos_end": start + 80,
        "incumbent": {
            "expectancy_r": incumbent,
            "max_drawdown_r": incumbent_dd,
            "n_trades": trades,
        },
        "challenger": {
            "expectancy_r": challenger,
            "max_drawdown_r": challenger_dd,
            "n_trades": trades,
        },
    }


class StrategyPromotionTests(unittest.TestCase):
    def test_promotes_only_after_sustained_oos_outperformance(self):
        result = evaluate_challenger_promotion(
            incumbent_id="core_v1",
            challenger_id="core_v2_candidate",
            folds=[fold(i) for i in range(5)],
        )
        self.assertEqual(result["decision"], "PROMOTE_RESEARCH")
        self.assertEqual(result["consecutive_passing_folds"], 5)
        self.assertFalse(result["deployment_eligible"])

    def test_does_not_promote_when_outperformance_is_not_sustained(self):
        rows = [fold(i) for i in range(5)]
        rows[2] = fold(2, challenger=0.01)
        result = evaluate_challenger_promotion(
            incumbent_id="core_v1", challenger_id="candidate", folds=rows)
        self.assertEqual(result["decision"], "KEEP_INCUMBENT")
        self.assertIn("insufficient_consecutive_outperformance", result["reasons"])

    def test_requires_minimum_trade_sample(self):
        result = evaluate_challenger_promotion(
            incumbent_id="core_v1", challenger_id="candidate",
            folds=[fold(i, trades=2) for i in range(5)])
        self.assertEqual(result["decision"], "KEEP_INCUMBENT")
        self.assertIn("insufficient_challenger_trades", result["reasons"])

    def test_rejects_candidate_with_materially_worse_drawdown(self):
        result = evaluate_challenger_promotion(
            incumbent_id="core_v1", challenger_id="candidate",
            folds=[fold(i, challenger_dd=9.0) for i in range(5)])
        self.assertEqual(result["decision"], "KEEP_INCUMBENT")
        self.assertIn("drawdown_guardrail_failed", result["reasons"])

    def test_rejects_overlapping_or_nonchronological_oos_windows(self):
        rows = [fold(i) for i in range(5)]
        rows[2]["oos_start"] = rows[1]["oos_end"] - 1
        with self.assertRaisesRegex(ValueError, "non-overlapping"):
            evaluate_challenger_promotion(
                incumbent_id="core_v1", challenger_id="candidate", folds=rows)

    def test_requires_cost_neutral_mode_to_be_explicit(self):
        with self.assertRaisesRegex(ValueError, "cost_mode"):
            evaluate_challenger_promotion(
                incumbent_id="core_v1", challenger_id="candidate",
                folds=[fold(i) for i in range(5)], cost_mode="estimated")

    def test_latest_sustained_streak_can_recover_after_older_failed_fold(self):
        rows = [fold(0, challenger=-0.50, trades=1)] + [fold(i) for i in range(1, 6)]
        result = evaluate_challenger_promotion(
            incumbent_id="core_v1", challenger_id="candidate", folds=rows)
        self.assertEqual(result["decision"], "PROMOTE_RESEARCH")
        self.assertEqual(result["consecutive_passing_folds"], 5)

    def test_insufficient_fold_history_never_promotes(self):
        result = evaluate_challenger_promotion(
            incumbent_id="core_v1", challenger_id="candidate",
            folds=[fold(i) for i in range(4)])
        self.assertEqual(result["decision"], "KEEP_INCUMBENT")
        self.assertIn("insufficient_consecutive_outperformance", result["reasons"])


if __name__ == "__main__":
    unittest.main()
