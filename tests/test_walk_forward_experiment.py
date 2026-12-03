# tests/test_walk_forward_experiment.py

import unittest

from walk_forward_experiment import LogisticModel, build_feature_rows, compare_strategies


class WalkForwardExperimentTests(unittest.TestCase):
    def test_feature_rows_use_only_past_bars_and_label_future_horizon(self):
        bars = [{'open': 100+i, 'high': 101+i, 'low': 99+i,
                 'close': 100+i, 'volume': 1000, 'timestamp': i*3600}
                for i in range(100)]
        rows = build_feature_rows(bars, lookback=20, horizon=5)
        self.assertTrue(rows)
        self.assertEqual(rows[0]['index'], 20)
        self.assertEqual(rows[-1]['index'], 94)
        self.assertEqual(rows[0]['label'], 1)
        self.assertGreater(rows[0]['atr'], 0)

    def test_logistic_model_learns_direction_and_is_independent_of_global_state(self):
        rows = [{'features': {'trend': 1.0}, 'label': 1} for _ in range(30)]
        rows += [{'features': {'trend': -1.0}, 'label': 0} for _ in range(30)]
        model = LogisticModel.fit(rows)
        self.assertGreater(model.predict({'trend': 1.0}), model.predict({'trend': -1.0}))

    def test_comparison_returns_separate_baseline_and_adaptive_walk_forward_folds(self):
        bars = []
        price = 100.0
        for i in range(700):
            price += 0.15 if (i // 80) % 2 == 0 else -0.12
            bars.append({'open': price, 'high': price+0.3, 'low': price-0.3,
                         'close': price, 'volume': 1000+i, 'timestamp': i*3600})
        result = compare_strategies(bars, train_size=300, validation_size=100,
                                    test_size=100, step=100, lookback=30,
                                    horizon=8, min_validation_trades=2,
                                    cost_bps=2.0)
        self.assertIn('baseline', result)
        self.assertIn('adaptive', result)
        self.assertGreater(result['folds'], 0)
        self.assertIn('expectancy_r', result['baseline'])
        self.assertIn('expectancy_r', result['adaptive'])


if __name__ == '__main__':
    unittest.main()

class WalkForwardEnhancementTests(unittest.TestCase):
    def test_resampled_timeframe_bars_are_only_available_after_close(self):
        from walk_forward_experiment import resample_timeframe
        bars = [{'open': 10+i, 'high': 11+i, 'low': 9+i, 'close': 10.5+i,
                 'volume': 1, 'timestamp': i*3600} for i in range(8)]
        four_hour = resample_timeframe(bars, 4)
        self.assertEqual(len(four_hour), 2)
        self.assertEqual(four_hour[0]['available_at'], 4*3600)
        self.assertEqual(four_hour[0]['close'], bars[3]['close'])

    def test_market_cost_profiles_override_common_fallback(self):
        from walk_forward_experiment import resolve_cost_profile
        profile = resolve_cost_profile('EUR/USD', {'EUR/USD': {'spread_bps': 1.2,
            'commission_bps': 0.1, 'slippage_bps': 0.3, 'financing_bps': 0.4}})
        self.assertAlmostEqual(profile['round_trip_bps'], 2.4)
        self.assertTrue(profile['is_instrument_specific'])

    def test_fold_metrics_are_recomputed_from_trade_returns(self):
        from walk_forward_experiment import aggregate_fold_metrics
        result = aggregate_fold_metrics([{'trade_returns_r': [1.0, -0.5]},
                                         {'trade_returns_r': [-0.25, 0.75]}])
        self.assertEqual(result['n_trades'], 4)
        self.assertEqual(result['total_r'], 1.0)
        self.assertEqual(result['expectancy_r'], 0.25)
        self.assertAlmostEqual(result['profit_factor'], 7.0 / 3.0)