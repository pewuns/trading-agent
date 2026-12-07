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
class SupportResistanceWalkForwardTests(unittest.TestCase):
    def test_sr_feature_rows_are_point_in_time_and_future_invariant(self):
        from walk_forward_experiment import build_feature_rows
        bars = []
        price = 100.0
        for i in range(260):
            price += (0.25 if (i // 18) % 2 == 0 else -0.22) + ((i % 5) - 2) * 0.015
            bars.append({'open': price - 0.05, 'high': price + 0.5,
                         'low': price - 0.5, 'close': price,
                         'volume': 1000, 'timestamp': i * 3600})
        rows = build_feature_rows(bars, lookback=30, horizon=8, include_sr=True)
        changed = [dict(bar) for bar in bars]
        for bar in changed[150:]:
            bar['high'] += 500
            bar['low'] += 500
            bar['close'] += 500
            bar['open'] += 500
        changed_rows = build_feature_rows(changed, lookback=30, horizon=8, include_sr=True)
        before = next(row for row in rows if row['index'] == 120)
        changed_before = next(row for row in changed_rows if row['index'] == 120)
        self.assertEqual(before['features'], changed_before['features'])
        self.assertIn('sr_support_distance_atr', before['features'])
        self.assertIn('mtf_alignment', before['features'])

    def test_sr_ablation_is_reported_separately_from_baseline(self):
        from walk_forward_experiment import compare_strategies
        bars = []
        price = 100.0
        for i in range(850):
            price += 0.12 if (i // 90) % 2 == 0 else -0.10
            bars.append({'open': price, 'high': price+0.4, 'low': price-0.4,
                         'close': price, 'volume': 1000, 'timestamp': i*3600})
        result = compare_strategies(bars, train_size=300, validation_size=100,
            test_size=100, step=100, lookback=30, horizon=8,
            min_validation_trades=2, include_sr=True)
        self.assertIn('adaptive_plus_sr', result)
        self.assertIn('sr_ablation', result)
        self.assertIn('mtf_alignment', result['sr_ablation'])
        self.assertIsInstance(result['adaptive_plus_sr']['sample_adequate'], bool)


    def test_resampler_rejects_incomplete_or_gapped_higher_timeframe_buckets(self):
        from walk_forward_experiment import resample_timeframe
        bars = [{'open': 10+i, 'high': 11+i, 'low': 9+i, 'close': 10.5+i,
                 'volume': 1, 'timestamp': i*3600} for i in range(4)]
        self.assertEqual(len(resample_timeframe(bars[:3], 4)), 0)
        gapped = [bars[0], bars[1], {**bars[2], 'timestamp': 3*3600}, bars[3]]
        self.assertEqual(len(resample_timeframe(gapped, 4)), 0)

class AssumedCostModelTests(unittest.TestCase):
    def test_assumed_cost_profile_keeps_variable_spread_and_unknown_slippage_unpriced(self):
        from walk_forward_experiment import resolve_cost_profile
        profile = resolve_cost_profile('EUR/USD', assumed_cost_profiles={'EUR/USD': {
            'spread_type': 'variable', 'spread_bps': None,
            'commission_bps_per_side': 0.0, 'slippage_bps_per_side': None,
            'financing_daily_pct': {'long': -0.007662, 'short': 0.002107}}})
        self.assertIsNone(profile['spread_bps'])
        self.assertIsNone(profile['slippage_bps_per_side'])
        self.assertFalse(profile['costs_complete'])
        self.assertNotIn('round_trip_bps', profile)

    def test_assumed_cost_cost_uses_executable_bid_ask_and_rollover_financing_without_fx_conversion(self):
        from walk_forward_experiment import calculate_assumed_cost_trade
        profile = {'spread_type': 'variable', 'spread_bps': None,
            'commission_bps_per_side': 0.0, 'slippage_bps_per_side': 0.0,
            'financing_daily_pct': {'long': -0.01, 'short': 0.02}}
        bars = [
            {'timestamp': 1704063600, 'open': 100, 'bid_open': 99.9, 'ask_open': 100.1},
            {'timestamp': 1704150000, 'close': 101, 'bid_close': 100.9, 'ask_close': 101.1},
        ]
        result = calculate_assumed_cost_trade(profile, bars, 0, 1, 1.0, 1.0)
        self.assertAlmostEqual(result['entry_execution_price'], 100.1)
        self.assertAlmostEqual(result['exit_execution_price'], 100.9)
        self.assertEqual(result['rollover_count_utc'], 1)
        self.assertAlmostEqual(result['financing_cost_price'], 0.01001)
        self.assertNotIn('currency_conversion', result)

    def test_evaluate_skips_zero_atr_rows_instead_of_creating_tiny_artificial_risk(self):
        from walk_forward_experiment import _evaluate
        class BullishModel:
            def predict(self, features):
                return 0.9
        bars = [
            {'timestamp': 1704063600, 'open': 100, 'high': 100, 'low': 100, 'close': 100,
             'bid_open': 99.99, 'ask_open': 100.01, 'bid_close': 99.99, 'ask_close': 100.01},
            {'timestamp': 1704150000, 'open': 100, 'high': 100, 'low': 100, 'close': 100,
             'bid_open': 99.99, 'ask_open': 100.01, 'bid_close': 99.99, 'ask_close': 100.01},
            {'timestamp': 1704236400, 'open': 101, 'high': 101, 'low': 101, 'close': 101,
             'bid_open': 100.99, 'ask_open': 101.01, 'bid_close': 100.99, 'ask_close': 101.01},
        ]
        profile = {'broker': 'EXTERNAL_BID_ASK_PROXY', 'spread_source': 'test',
            'commission_bps_per_side': 0.0, 'financing_daily_pct': {'long': 0.0, 'short': 0.0}}
        result = _evaluate([{'index': 0, 'features': {}, 'atr': 0.0}], bars, BullishModel(),
            0.5, 1, 0.0, cost_profile=profile)
        self.assertEqual(result['n_trades'], 0)

    def test_evaluate_skips_trades_when_quote_spread_is_at_least_the_atr_risk_distance(self):
        from walk_forward_experiment import _evaluate
        class BullishModel:
            def predict(self, features):
                return 0.9
        bars = [
            {'timestamp': 1704063600, 'open': 100, 'high': 100.001, 'low': 99.999, 'close': 100,
             'bid_open': 99.99, 'ask_open': 100.01, 'bid_close': 99.99, 'ask_close': 100.01},
            {'timestamp': 1704150000, 'open': 100, 'high': 100.001, 'low': 99.999, 'close': 100,
             'bid_open': 99.99, 'ask_open': 100.01, 'bid_close': 99.99, 'ask_close': 100.01},
            {'timestamp': 1704236400, 'open': 100.1, 'high': 100.101, 'low': 100.099, 'close': 100.1,
             'bid_open': 100.09, 'ask_open': 100.11, 'bid_close': 100.09, 'ask_close': 100.11},
        ]
        profile = {'broker': 'EXTERNAL_BID_ASK_PROXY', 'spread_source': 'test',
            'commission_bps_per_side': 0.0, 'financing_daily_pct': {'long': 0.0, 'short': 0.0}}
        result = _evaluate([{'index': 0, 'features': {}, 'atr': 0.001}], bars, BullishModel(),
            0.5, 1, 0.0, cost_profile=profile)
        self.assertEqual(result['n_trades'], 0)

    def test_external_bid_ask_proxy_uses_executable_sides_and_static_financing_assumptions_without_claiming_complete_costs(self):
        from walk_forward_experiment import calculate_external_quote_cost
        profile = {'financing_daily_pct': {'long': -0.01, 'short': 0.02},
                   'commission_bps_per_side': 0.0, 'slippage_bps_per_side': None}
        bars = [
            {'timestamp': 1704063600, 'open': 100, 'bid_open': 99.9, 'ask_open': 100.1},
            {'timestamp': 1704150000, 'close': 101, 'bid_close': 100.9, 'ask_close': 101.1},
        ]
        result = calculate_external_quote_cost(profile, bars, 0, 1, 1.0, 1.0)
        self.assertAlmostEqual(result['entry_execution_price'], 100.1)
        self.assertAlmostEqual(result['exit_execution_price'], 100.9)
        self.assertEqual(result['rollover_count_utc'], 1)
        self.assertAlmostEqual(result['financing_cost_price'], 0.01001)
        self.assertFalse(result['costs_complete'])
        self.assertFalse(result['slippage_included'])
        self.assertFalse(result['currency_conversion_included'])

    def test_evaluate_applies_external_bid_ask_execution_instead_of_flat_cost_fallback(self):
        from walk_forward_experiment import _evaluate
        class BullishModel:
            def predict(self, features):
                return 0.9
        bars = [
            {'timestamp': 1704063600, 'open': 100, 'high': 101, 'low': 99, 'close': 100,
             'bid_open': 99.9, 'ask_open': 100.1, 'bid_close': 99.9, 'ask_close': 100.1},
            {'timestamp': 1704150000, 'open': 100, 'high': 101, 'low': 99, 'close': 100,
             'bid_open': 99.9, 'ask_open': 100.1, 'bid_close': 99.9, 'ask_close': 100.1},
            {'timestamp': 1704236400, 'open': 101, 'high': 102, 'low': 100, 'close': 101,
             'bid_open': 100.9, 'ask_open': 101.1, 'bid_close': 100.9, 'ask_close': 101.1},
        ]
        profile = {'broker': 'EXTERNAL_BID_ASK_PROXY', 'spread_source': 'Dukascopy',
            'commission_bps_per_side': 0.0, 'financing_daily_pct': {'long': -0.01, 'short': 0.02}}
        result = _evaluate([{'index': 0, 'features': {}, 'atr': 1.0}], bars, BullishModel(),
            0.5, 1, 999.0, cost_profile=profile)
        expected = (100.9 - 100.1) / 1.5 - (100.1 * 0.01 / 100.0) / 1.5
        self.assertAlmostEqual(result['trade_returns_r'][0], expected)

    def test_assumed_cost_cost_refuses_missing_bid_ask_or_unknown_slippage(self):
        from walk_forward_experiment import calculate_assumed_cost_trade
        profile = {'spread_type': 'variable', 'spread_bps': None,
            'commission_bps_per_side': 0.0, 'slippage_bps_per_side': None,
            'financing_daily_pct': {'long': -0.01, 'short': 0.02}}
        with self.assertRaisesRegex(ValueError, 'slippage'):
            calculate_assumed_cost_trade(profile, [{'timestamp': 1, 'open': 100},
                {'timestamp': 86401, 'close': 101}], 0, 1, 1.0, 1.0)
        profile['slippage_bps_per_side'] = 0.0
        with self.assertRaisesRegex(ValueError, 'bid/ask'):
            calculate_assumed_cost_trade(profile, [{'timestamp': 1, 'open': 100},
                {'timestamp': 86401, 'close': 101}], 0, 1, 1.0, 1.0)

class BidAskCsvIngestionTests(unittest.TestCase):
    def test_loads_bid_ask_quotes_as_midpoint_bars_for_features(self):
        import csv, tempfile
        from pathlib import Path
        from walk_forward_experiment import load_bid_ask_csv
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'EUR_USD.csv'
            fields = ['timestamp','bid_open','bid_high','bid_low','bid_close',
                      'ask_open','ask_high','ask_low','ask_close','volume']
            with path.open('w', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader()
                writer.writerow(dict(timestamp='2026-01-01T10:00:00Z', bid_open=1.1,
                    bid_high=1.12,bid_low=1.09,bid_close=1.11,ask_open=1.1002,
                    ask_high=1.1202,ask_low=1.0902,ask_close=1.1102,volume=100))
            bars = load_bid_ask_csv(path)
            self.assertEqual(len(bars), 1)
            self.assertAlmostEqual(bars[0]['open'], 1.1001)
            self.assertAlmostEqual(bars[0]['close'], 1.1101)
            self.assertAlmostEqual(bars[0]['bid_open'], 1.1)
            self.assertAlmostEqual(bars[0]['ask_close'], 1.1102)

    def test_rejects_crossed_quotes_duplicate_timestamps_and_missing_columns(self):
        import csv, tempfile
        from pathlib import Path
        from walk_forward_experiment import load_bid_ask_csv
        fields = ['timestamp','bid_open','bid_high','bid_low','bid_close',
                  'ask_open','ask_high','ask_low','ask_close']
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'bad.csv'
            def write(rows, columns=fields):
                with path.open('w', newline='') as stream:
                    writer = csv.DictWriter(stream, fieldnames=columns, extrasaction='ignore'); writer.writeheader(); writer.writerows(rows)
            crossed = dict(timestamp='2026-01-01T10:00:00Z',bid_open=2,bid_high=2,bid_low=2,bid_close=2,
                ask_open=1,ask_high=1,ask_low=1,ask_close=1)
            write([crossed])
            with self.assertRaisesRegex(ValueError, 'ask.*bid'):
                load_bid_ask_csv(path)
            valid = dict(timestamp='2026-01-01T10:00:00Z',bid_open=1,bid_high=1,bid_low=1,bid_close=1,
                ask_open=1.1,ask_high=1.1,ask_low=1.1,ask_close=1.1)
            write([valid, valid])
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                load_bid_ask_csv(path)
            write([valid], columns=['timestamp','bid_open'])
            with self.assertRaisesRegex(ValueError, 'missing columns'):
                load_bid_ask_csv(path)
