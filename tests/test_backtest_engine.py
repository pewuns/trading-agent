import unittest
from datetime import datetime, timedelta, timezone

from backtest_engine import align_timeframes_at, simulate_trade, chronological_walk_forward_splits


class BacktestEngineTests(unittest.TestCase):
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
