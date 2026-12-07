import unittest
from datetime import datetime, timezone

from robustness_suite import (
    summarize_wfe,
    calculate_wfe, plateau_test, monte_carlo_stress,
    atr_dynamic_slippage_bps, validate_timestamp_integrity,
    validate_no_lookahead, session_window_utc,
)


class RobustnessSuiteTests(unittest.TestCase):
    def test_wfe_summary_uses_true_median_and_fold_pass_share(self):
        summary = summarize_wfe([
            {'eligible': True, 'wfe': 0.4}, {'eligible': True, 'wfe': 0.8},
            {'eligible': True, 'wfe': -0.2}, {'eligible': True, 'wfe': 0.6},
            {'eligible': False, 'wfe': None},
        ])
        self.assertAlmostEqual(summary['median_wfe'], 0.5)
        self.assertEqual(summary['eligible_folds'], 4)
        self.assertAlmostEqual(summary['pass_ratio'], 0.5)
        self.assertFalse(summary['pass'])

    def test_wfe_uses_oos_to_is_ratio_and_flags_nonpositive_is(self):
        self.assertAlmostEqual(calculate_wfe(0.10, 0.08)['wfe'], 0.8)
        self.assertFalse(calculate_wfe(-0.1, 0.1)['eligible'])

    def test_plateau_requires_neighbouring_parameter_stability(self):
        result = plateau_test({'rsi': 7}, [
            {'params': {'rsi': 6}, 'expectancy_r': 0.11},
            {'params': {'rsi': 7}, 'expectancy_r': 0.12},
            {'params': {'rsi': 8}, 'expectancy_r': 0.10},
        ], min_relative_to_best=0.75)
        self.assertTrue(result['plateau_pass'])
        self.assertEqual(result['neighbour_count'], 2)

    def test_monte_carlo_is_reproducible_and_runs_1000_iterations(self):
        result = monte_carlo_stress([0.5, -0.4, 0.2, -0.1] * 8, iterations=1000, seed=7)
        self.assertEqual(result['iterations'], 1000)
        self.assertEqual(result, monte_carlo_stress([0.5, -0.4, 0.2, -0.1] * 8, iterations=1000, seed=7))

    def test_monte_carlo_charges_atr_dependent_slippage_on_both_sides(self):
        quiet = [{'net_r': 0.2, 'atr': 0.1, 'price': 100, 'risk_price': 2}] * 20
        volatile = [{'net_r': 0.2, 'atr': 2.0, 'price': 100, 'risk_price': 2}] * 20
        quiet_result = monte_carlo_stress(quiet, iterations=1000, seed=3)
        volatile_result = monte_carlo_stress(volatile, iterations=1000, seed=3)
        self.assertLess(volatile_result['expectancy_median_r'], quiet_result['expectancy_median_r'])

    def test_dynamic_slippage_increases_with_atr_and_is_capped(self):
        low = atr_dynamic_slippage_bps(atr=0.5, price=100, base_bps=0.2, atr_factor=1, cap_bps=50)
        high = atr_dynamic_slippage_bps(atr=5, price=100, base_bps=0.2, atr_factor=1, cap_bps=50)
        self.assertGreater(high, low)
        self.assertLessEqual(high, 50)

    def test_timestamp_integrity_rejects_naive_and_unsorted_timestamps(self):
        with self.assertRaises(ValueError):
            validate_timestamp_integrity([datetime(2026, 1, 1)])
        with self.assertRaises(ValueError):
            validate_timestamp_integrity([datetime(2026, 1, 2, tzinfo=timezone.utc), datetime(2026, 1, 1, tzinfo=timezone.utc)])

    def test_lookahead_check_compares_full_and_truncated_snapshots(self):
        factory = lambda i, data: {'close': data[i], 'feature': sum(data[:i+1])}
        self.assertTrue(validate_no_lookahead([1, 2, 3, 4], factory, indices=[1, 2]))
        leaking = lambda i, data: {'close': data[i], 'future': sum(data)}
        with self.assertRaises(ValueError):
            validate_no_lookahead([1, 2, 3, 4], leaking, indices=[1, 2])

    def test_dst_session_window_returns_utc_instants_for_each_date(self):
        winter = session_window_utc('2026-01-15', 'Europe/Warsaw', '09:00', '10:00')
        summer = session_window_utc('2026-07-15', 'Europe/Warsaw', '09:00', '10:00')
        self.assertEqual(winter[0].hour, 8)
        self.assertEqual(summer[0].hour, 7)


if __name__ == '__main__':
    unittest.main()
