import unittest
from datetime import datetime, timedelta, timezone

from signals.outcomes import calculate_trade_result, evaluate_forced_exit


class ForcedExitTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)

    def signal(self, direction="LONG", mae=-0.5, mfe=1.0):
        return {
            "direction": direction,
            "entry": 100.0,
            "stop_loss": 98.5 if direction == "LONG" else 101.5,
            "risk_distance": 1.5,
            "mae_percent": mae,
            "mfe_percent": mfe,
            "spread_abs_estimate": 0.15,
            "costs_verified": True,
        }

    def test_session_exit_precedes_max_age_and_uses_last_closed_bar_time(self):
        signal = self.signal()
        bar_close = self.now - timedelta(minutes=15)
        result = evaluate_forced_exit(
            signal, 101.0, age_hours=72, max_age_hours=48,
            session_exit=True, session_exit_at=bar_close, now=self.now,
        )
        self.assertEqual(result["exit_reason"], "session_end")
        self.assertEqual(result["exit_at"], bar_close)
        self.assertEqual(result["outcome"], "timeout")
        self.assertAlmostEqual(result["mae_percent"], -0.5)
        self.assertAlmostEqual(result["mfe_percent"], 1.0)

    def test_max_age_exit_uses_now_and_marks_to_market_long(self):
        result = evaluate_forced_exit(
            self.signal(), 101.0, age_hours=49, max_age_hours=48,
            session_exit=False, session_exit_at=None, now=self.now,
        )
        self.assertEqual(result["exit_reason"], "max_age")
        self.assertEqual(result["exit_at"], self.now)
        self.assertAlmostEqual(result["mae_percent"], -0.5)
        self.assertAlmostEqual(result["mfe_percent"], 1.0)

    def test_short_timeout_tracks_adverse_and_favorable_move_in_short_direction(self):
        result = evaluate_forced_exit(
            self.signal("SHORT"), 102.0, age_hours=49, max_age_hours=48,
            session_exit=False, session_exit_at=None, now=self.now,
        )
        self.assertAlmostEqual(result["mae_percent"], -2.0)
        self.assertAlmostEqual(result["mfe_percent"], 1.0)

    def test_no_forced_exit_without_current_price_or_before_max_age(self):
        signal = self.signal()
        self.assertIsNone(evaluate_forced_exit(
            signal, None, age_hours=72, max_age_hours=48,
            session_exit=True, session_exit_at=self.now, now=self.now,
        ))
        self.assertIsNone(evaluate_forced_exit(
            signal, 101.0, age_hours=47, max_age_hours=48,
            session_exit=False, session_exit_at=None, now=self.now,
        ))


class TradeResultTests(unittest.TestCase):
    def test_result_preserves_gross_spread_adjusted_and_verified_net_r(self):
        result = calculate_trade_result(
            direction="LONG", entry=100.0, exit_price=102.5,
            risk_distance=1.5, spread_abs_estimate=0.15, costs_verified=True,
        )
        self.assertAlmostEqual(result["gross_r_multiple"], 2.5 / 1.5)
        self.assertAlmostEqual(result["spread_cost_r"], 0.1)
        self.assertAlmostEqual(result["r_multiple"], 2.5 / 1.5 - 0.1)
        self.assertAlmostEqual(result["net_r_multiple"], 2.5 / 1.5 - 0.1)

    def test_unverified_costs_keep_net_r_unknown(self):
        result = calculate_trade_result(
            direction="SHORT", entry=100.0, exit_price=101.5,
            risk_distance=1.5, spread_abs_estimate=0.15, costs_verified=False,
        )
        self.assertAlmostEqual(result["gross_r_multiple"], -1.0)
        self.assertAlmostEqual(result["r_multiple"], -1.1)
        self.assertIsNone(result["net_r_multiple"])

    def test_zero_risk_distance_returns_zero_r_without_division(self):
        result = calculate_trade_result(
            direction="LONG", entry=100.0, exit_price=102.0,
            risk_distance=0, spread_abs_estimate=0.15, costs_verified=False,
        )
        self.assertEqual(result["gross_r_multiple"], 0.0)
        self.assertEqual(result["spread_cost_r"], 0.0)
        self.assertEqual(result["r_multiple"], 0.0)


if __name__ == "__main__":
    unittest.main()
