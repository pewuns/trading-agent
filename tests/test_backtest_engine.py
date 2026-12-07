import unittest
from datetime import datetime, timedelta, timezone

from backtest_engine import (
    align_timeframes_at, filter_closed_ohlcv, simulate_trade,
    chronological_walk_forward_splits,
)


class BacktestEngineTests(unittest.TestCase):
    def test_filter_closed_ohlcv_excludes_the_current_incomplete_bar(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        data = {
            'timestamps': [start.timestamp(), (start + timedelta(hours=1)).timestamp()],
            'opens': [100, 101], 'highs': [102, 103],
            'lows': [99, 100], 'prices': [101, 102], 'volumes': [10, 20],
        }
        filtered = filter_closed_ohlcv(
            data, 3600, start + timedelta(hours=1, minutes=15)
        )
        self.assertEqual(filtered['timestamps'], [start.timestamp()])
        self.assertEqual(filtered['prices'], [101])
        self.assertEqual(filtered['volumes'], [10])

    def test_filter_closed_ohlcv_returns_none_when_no_bar_is_complete(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        data = {
            'timestamps': [start.timestamp()],
            'opens': [100], 'highs': [102], 'lows': [99],
            'prices': [101], 'volumes': [10],
        }
        self.assertIsNone(filter_closed_ohlcv(data, 3600, start + timedelta(minutes=59)))

    def test_alignment_uses_only_completed_bars_at_or_before_decision_time(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        frames = {
            '5m': [
                {'timestamp': start, 'available_at': start + timedelta(minutes=5), 'close': 1},
                {'timestamp': start + timedelta(minutes=5), 'available_at': start + timedelta(minutes=10), 'close': 2},
            ],
            '1h': [
                {'timestamp': start, 'available_at': start + timedelta(hours=1), 'close': 10},
            ],
        }
        aligned = align_timeframes_at(frames, start + timedelta(minutes=10))
        self.assertEqual(aligned['5m']['close'], 2)
        self.assertIsNone(aligned['1h'])

    def test_trade_enters_next_bar_open_and_charges_costs(self):
        bars = [
            {'open': 100, 'high': 101, 'low': 99, 'close': 100},
            {'open': 100, 'high': 104, 'low': 99.5, 'close': 103},
        ]
        result = simulate_trade(bars, 0, 'LONG', 98, 103, spread_abs=0.2,
                                commission_abs=0.05, slippage_abs=0.05)
        self.assertEqual(result['outcome'], 'win')
        self.assertLess(result['net_r'], result['gross_r'])
        self.assertGreater(result['entry_price'], 100)

    def test_net_r_matches_execution_prices_without_double_charging_entry_costs(self):
        bars = [
            {'open': 100, 'high': 101, 'low': 99, 'close': 100},
            {'open': 100, 'high': 111, 'low': 99, 'close': 110},
        ]
        result = simulate_trade(
            bars, 0, 'LONG', 90, 110, max_bars=1,
            spread_abs=2, slippage_abs=1,
            commission_abs=0.1, financing_abs=0.1,
        )
        execution_pnl_r = (
            result['exit_price'] - result['entry_price'] - 2 * 0.1 - 0.1
        ) / 10
        self.assertAlmostEqual(result['gross_r'], 1.0)
        self.assertAlmostEqual(result['costs_r'], 0.43)
        self.assertAlmostEqual(result['net_r'], 0.57)
        self.assertAlmostEqual(result['net_r'], execution_pnl_r)

    def test_same_bar_stop_and_target_resolves_conservatively_to_stop(self):
        bars = [
            {'open': 100, 'high': 104, 'low': 97, 'close': 101},
            {'open': 100, 'high': 104, 'low': 97, 'close': 101},
        ]
        result = simulate_trade(bars, 0, 'LONG', 98, 103)
        self.assertEqual(result['outcome'], 'loss')

    def test_walk_forward_splits_are_chronological_and_non_overlapping(self):
        splits = chronological_walk_forward_splits(100, train_size=50, validation_size=20, test_size=10, step=10)
        self.assertTrue(splits)
        for train, validation, test in splits:
            self.assertLess(train.stop, validation.start + 1)
            self.assertLess(validation.stop, test.start + 1)
            self.assertEqual(train.stop, validation.start)
            self.assertEqual(validation.stop, test.start)


if __name__ == '__main__':
    unittest.main()

class BacktestCompatibilityTests(unittest.TestCase):
    def test_legacy_backtest_imports_production_agent_adapter(self):
        import backtest
        import agent
        self.assertIs(backtest.tb, agent)
        self.assertTrue(hasattr(backtest.tb, 'get_price_data'))

class ResamplingTests(unittest.TestCase):
    def test_four_hour_resampling_does_not_join_candles_across_session_gap(self):
        from agent import resample_ohlcv
        start = datetime(2026, 1, 1, 9, tzinfo=timezone.utc).timestamp()
        timestamps = [start + day * 86400 + hour * 3600
                      for day in range(5) for hour in range(4)]
        data = {
            'opens': list(range(100, 120)), 'highs': list(range(101, 121)),
            'lows': list(range(99, 119)), 'prices': list(range(100, 120)),
            'volumes': [10] * 20, 'timestamps': timestamps,
        }
        result = resample_ohlcv(data, 4)
        self.assertEqual(result['prices'], [103, 107, 111, 115, 119])
        self.assertEqual(result['timestamps'], [timestamps[index] for index in (3, 7, 11, 15, 19)])

class MtfSafetyTests(unittest.TestCase):
    def test_mtf_score_refuses_to_fall_back_to_single_timeframe(self):
        from backtest_mtf import _score_at_bar_mtf
        start = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()
        frames = {'15m': [{'timestamp': start, 'available_at': start + 900,
                           'open': 1, 'high': 2, 'low': 0, 'close': 1, 'volume': 10}]}
        self.assertIsNone(_score_at_bar_mtf(frames, 0, {'15m': 1}))
