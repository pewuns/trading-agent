import math
import unittest
from datetime import datetime, timezone

from strategies.historical_snapshots import build_quote_snapshot_factory
from strategies.interface import MarketSnapshot, StrategyContext
from strategies.legacy_current import LegacyCurrentStrategy
from strategies.trend_pullback import TrendPullbackStrategy
from multi_strategy_backtest import run_multi_strategy_backtest, run_multi_strategy_walk_forward


def make_bars(count=1100, drift=0.03):
    rows = []
    start = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()
    price = 100.0
    for index in range(count):
        previous = price
        price += drift + (0.15 if index % 17 < 9 else -0.08)
        high, low = max(previous, price) + 0.2, min(previous, price) - 0.2
        timestamp = start + index * 3600
        rows.append({
            'timestamp': timestamp,
            'bid_open': previous - 0.05, 'bid_high': high - 0.05,
            'bid_low': low - 0.05, 'bid_close': price - 0.05,
            'ask_open': previous + 0.05, 'ask_high': high + 0.05,
            'ask_low': low + 0.05, 'ask_close': price + 0.05,
        })
    return rows


class HistoricalSnapshotTests(unittest.TestCase):
    def test_snapshot_uses_only_completed_hour_and_completed_higher_timeframes(self):
        bars = make_bars()
        factory = build_quote_snapshot_factory(bars, 'DAX')
        snapshot = factory(500)
        self.assertIsInstance(snapshot, MarketSnapshot)
        self.assertEqual(snapshot.timestamp.timestamp(), bars[500]['timestamp'] + 3600)
        self.assertIn('ema200', snapshot.indicators)
        self.assertIn('higher_tf_trend', snapshot.indicators)
        self.assertIn('trend_score', snapshot.context)

    def test_snapshot_is_identical_when_future_bars_are_removed(self):
        bars = make_bars()
        full = build_quote_snapshot_factory(bars, 'DAX')(500)
        truncated = build_quote_snapshot_factory(bars[:501], 'DAX')(500)
        self.assertEqual(full.price, truncated.price)
        self.assertEqual(full.indicators, truncated.indicators)
        self.assertEqual(full.context, truncated.context)

    def test_snapshot_rejects_unsorted_or_crossed_quote_history(self):
        bars = make_bars(300)
        bars[10]['bid_open'] = bars[10]['ask_open'] + 1
        with self.assertRaisesRegex(ValueError, 'crossed'):
            build_quote_snapshot_factory(bars, 'DAX')

    def test_both_real_strategies_run_through_the_shared_portfolio_engine(self):
        bars = make_bars(1100)
        quote_bars = []
        for row in bars:
            quote_bars.append({
                'timestamp': row['timestamp'],
                'bid_open': row['bid_open'], 'bid_high': row['bid_high'],
                'bid_low': row['bid_low'], 'bid_close': row['bid_close'],
                'ask_open': row['ask_open'], 'ask_high': row['ask_high'],
                'ask_low': row['ask_low'], 'ask_close': row['ask_close'],
            })
        factory = build_quote_snapshot_factory(quote_bars, 'DAX')
        result = run_multi_strategy_backtest(
            quote_bars, 'DAX', [LegacyCurrentStrategy(threshold=0.1), TrendPullbackStrategy()],
            factory, {'commission_bps_per_side': 0.0,
                      'financing_daily_pct': {'long': 0.0, 'short': 0.0}},
            execution_options={'slippage_bps_per_side': None, 'eod_close': False,
                               'weekend_close': False},
        )
        self.assertEqual(set(result['strategies']), {
            'current_scoring_proxy_v1', 'trend_pullback_v1'
        })
        for strategy_result in result['strategies'].values():
            self.assertFalse(strategy_result['costs_complete'])

    def test_frozen_walk_forward_runs_both_real_strategies_on_same_folds(self):
        quote_bars = make_bars(1100)
        factory = build_quote_snapshot_factory(quote_bars, 'DAX')
        result = run_multi_strategy_walk_forward(
            quote_bars, 'DAX', [LegacyCurrentStrategy(threshold=0.1), TrendPullbackStrategy()],
            factory, {'commission_bps_per_side': 0.0,
                      'financing_daily_pct': {'long': 0.0, 'short': 0.0}},
            train_size=500, validation_size=100, test_size=100, step=100,
            embargo_bars=24,
            execution_options={'slippage_bps_per_side': None, 'eod_close': False,
                               'weekend_close': False},
        )
        self.assertGreater(len(result['folds']), 0)
        self.assertEqual(set(result['summary']), {
            'current_scoring_proxy_v1', 'trend_pullback_v1'
        })

    def test_legacy_strategy_adapter_uses_extracted_current_scoring_core(self):
        strategy = LegacyCurrentStrategy(threshold=0.1)
        snapshot = build_quote_snapshot_factory(make_bars(), 'DAX')(1000)
        signal = strategy.generate_signal(snapshot, StrategyContext())
        if signal is not None:
            self.assertEqual(signal.strategy_id, strategy.strategy_id)
            self.assertGreater(signal.position_plan.take_profit, signal.entry)
            self.assertLess(signal.position_plan.stop_loss, signal.entry)


if __name__ == '__main__':
    unittest.main()
