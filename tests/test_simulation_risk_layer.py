import unittest
from datetime import datetime, timezone, timedelta

from simulation_risk_layer import apply_simulated_risk_layer


def bars(count=12):
    start = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)
    return [{'timestamp': (start + timedelta(hours=i)).timestamp()} for i in range(count)]


def trade(strategy, entry, exit_, net_r):
    return {
        'strategy_id': strategy, 'signal_index': entry - 1,
        'entry_index': entry, 'exit_index': exit_,
        'net_r': net_r, 'risk_price': 1.0,
    }


class SimulationRiskLayerTests(unittest.TestCase):
    def test_enforces_portfolio_wide_concurrent_and_total_open_risk_limits(self):
        result = apply_simulated_risk_layer(
            [trade('a', 1, 5, 1), trade('b', 2, 6, 1), trade('c', 3, 7, 1)],
            bars(),
        )
        self.assertEqual(len(result['accepted_trades']), 2)
        self.assertEqual(result['blocked_trades'][0]['risk_block_reason'],
                         'max_concurrent_positions')
        self.assertEqual(result['max_observed_open_risk_pct'], 2.0)

    def test_strategy_cannot_hold_two_positions_even_when_portfolio_capacity_remains(self):
        result = apply_simulated_risk_layer(
            [trade('same', 1, 6, 1), trade('same', 2, 5, 1)], bars(),
        )
        self.assertEqual(len(result['accepted_trades']), 1)
        self.assertEqual(result['blocked_trades'][0]['risk_block_reason'],
                         'strategy_position_already_open')

    def test_daily_loss_kill_switch_blocks_later_entries(self):
        result = apply_simulated_risk_layer(
            [trade('a', 1, 2, -3.2), trade('b', 3, 4, 1)],
            bars(),
        )
        self.assertEqual(len(result['accepted_trades']), 1)
        self.assertEqual(result['blocked_trades'][0]['risk_block_reason'],
                         'daily_loss_kill_switch')
        self.assertEqual(result['kill_switch_days'], ['2026-01-05'])

    def test_max_daily_entries_is_shared_across_strategy_books(self):
        result = apply_simulated_risk_layer(
            [trade('a', 1, 2, 0.2), trade('b', 3, 4, 0.2),
             trade('c', 5, 6, 0.2), trade('d', 7, 8, 0.2)],
            bars(),
        )
        self.assertEqual(len(result['accepted_trades']), 3)
        self.assertEqual(result['blocked_trades'][0]['risk_block_reason'],
                         'max_trades_per_day')

    def test_strategy_specific_daily_trade_limit_is_preserved(self):
        result = apply_simulated_risk_layer(
            [trade('mean_reversion', 1, 2, 0.2),
             trade('mean_reversion', 3, 4, 0.2),
             trade('mean_reversion', 5, 6, 0.2)],
            bars(), strategy_max_trades_per_day={'mean_reversion': 2},
        )
        self.assertEqual(len(result['accepted_trades']), 2)
        self.assertEqual(result['blocked_trades'][0]['risk_block_reason'],
                         'strategy_max_trades_per_day')

    def test_open_positions_consume_shared_risk_budget(self):
        open_positions = [{
            'strategy_id': 'a', 'signal_index': 0, 'entry_index': 1,
            'direction': 'LONG', 'entry_price': 100, 'stop_loss': 99,
        }]
        result = apply_simulated_risk_layer([], bars(), open_positions=open_positions)
        self.assertEqual(len(result['accepted_open_positions']), 1)
        self.assertEqual(result['open_risk_pct'], 1.0)

    def test_invalid_risk_configuration_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'max_open_risk_pct'):
            apply_simulated_risk_layer([], bars(), max_open_risk_pct=0.5,
                                       risk_per_trade_pct=1.0)


if __name__ == '__main__':
    unittest.main()
