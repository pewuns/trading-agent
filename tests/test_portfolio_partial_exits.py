import unittest
from datetime import datetime, timezone

from backtest_engine import simulate_portfolio


def bar(index, bid_open=100.0, bid_high=100.5, bid_low=99.5, bid_close=100.0):
    return {
        'timestamp': datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp() + index * 900,
        'bid_open': bid_open, 'bid_high': bid_high, 'bid_low': bid_low, 'bid_close': bid_close,
        'ask_open': bid_open + 0.1, 'ask_high': bid_high + 0.1,
        'ask_low': bid_low + 0.1, 'ask_close': bid_close + 0.1,
    }


class PartialExitTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'commission_bps_per_side': 0.0,
                        'financing_daily_pct': {'long': 0.0, 'short': 0.0}}

    def test_tp1_closes_half_and_moves_remaining_stop_to_break_even(self):
        bars = [bar(0), bar(1), bar(2, 100.2, 101.2, 100.3, 101.0),
                bar(3, 100.2, 100.5, 100.0, 100.2), bar(4)]
        result = simulate_portfolio(
            bars, {0: {'direction': 'LONG', 'stop_loss': 98.0, 'take_profit': 103.0,
                       'partial_take_profit': 101.0, 'partial_fraction': 0.5,
                       'move_stop_to_entry_after_partial': True}}, self.profile, cost_mode='included',
            bar_seconds=900, slippage_bps_per_side=0, eod_close=False, weekend_close=False,
            daily_loss_limit_r=None, max_trades_per_day=None,
        )
        trade = result['trades'][0]
        self.assertEqual(len(trade['partial_exits']), 1)
        self.assertAlmostEqual(trade['partial_exits'][0]['fraction'], 0.5)
        self.assertEqual(trade['exit_reason'], 'stop_loss')
        self.assertAlmostEqual(trade['remaining_fraction_at_final_exit'], 0.5)
        self.assertAlmostEqual(trade['stop_loss'], trade['entry_price'])
        self.assertGreater(trade['net_r'], 0)

    def test_stop_wins_if_stop_and_tp1_are_both_inside_same_bar(self):
        bars = [bar(0), bar(1), bar(2, 100.0, 101.2, 97.0, 100.0), bar(3)]
        result = simulate_portfolio(
            bars, {0: {'direction': 'LONG', 'stop_loss': 98.0, 'take_profit': 103.0,
                       'partial_take_profit': 101.0, 'partial_fraction': 0.5}}, self.profile,
            bar_seconds=900, slippage_bps_per_side=0, eod_close=False, weekend_close=False,
            daily_loss_limit_r=None, max_trades_per_day=None,
        )
        trade = result['trades'][0]
        self.assertEqual(trade['exit_reason'], 'stop_loss')
        self.assertEqual(trade['partial_exits'], [])

    def test_explicit_none_disables_global_max_holding_override(self):
        bars = [bar(0), bar(1), bar(2), bar(3, 100.0, 103.5, 99.5, 103.0), bar(4)]
        result = simulate_portfolio(
            bars, {0: {'direction': 'LONG', 'stop_loss': 98.0, 'take_profit': 103.0,
                       'max_holding_bars': None}}, self.profile, cost_mode='included',
            max_bars=1, bar_seconds=900, slippage_bps_per_side=0,
            eod_close=False, weekend_close=False, daily_loss_limit_r=None,
            max_trades_per_day=None,
        )
        self.assertEqual(result['trades'][0]['exit_reason'], 'take_profit')
        self.assertIsNone(result['trades'][0]['max_holding_bars'])

    def test_rejects_partial_target_outside_final_target(self):
        bars = [bar(i) for i in range(4)]
        with self.assertRaisesRegex(ValueError, 'partial_take_profit'):
            simulate_portfolio(
                bars, {0: {'direction': 'LONG', 'stop_loss': 98.0, 'take_profit': 103.0,
                           'partial_take_profit': 104.0}}, self.profile, cost_mode='included',
                bar_seconds=900, slippage_bps_per_side=0, eod_close=False, weekend_close=False,
            )
