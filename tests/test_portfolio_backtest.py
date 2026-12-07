import unittest
from datetime import datetime, timezone

from backtest_engine import simulate_portfolio


def bar(ts, bid=100.0, ask=100.2, high=101.0, low=99.0):
    return {
        'timestamp': datetime.fromisoformat(ts).replace(tzinfo=timezone.utc).timestamp(),
        'bid_open': bid, 'bid_high': high, 'bid_low': low, 'bid_close': bid,
        'ask_open': ask, 'ask_high': high + 0.2, 'ask_low': low + 0.2, 'ask_close': ask,
    }


class PortfolioBacktestTests(unittest.TestCase):
    def profile(self):
        return {'commission_bps_per_side': 0.0,
                'financing_daily_pct': {'long': -0.01, 'short': 0.005}}

    def test_long_uses_ask_entry_bid_exit_and_embedded_spread_once(self):
        bars = [bar('2026-01-05T10:00:00', bid=100, ask=100.2),
                bar('2026-01-05T11:00:00', bid=100, ask=100.2, high=101, low=99),
                bar('2026-01-05T12:00:00', bid=102, ask=102.2, high=103, low=101)]
        result = simulate_portfolio(bars, {0: {'direction': 'LONG', 'stop_loss': 98, 'take_profit': 102}},
                                    self.profile(), max_bars=2, slippage_bps_per_side=0.0, cost_mode='included',
                                    eod_close=False, weekend_close=False)
        trade = result['trades'][0]
        self.assertAlmostEqual(trade['entry_price'], 100.2)
        self.assertAlmostEqual(trade['exit_price'], 102.0)
        self.assertEqual(trade['exit_reason'], 'take_profit')
        self.assertFalse(trade['costs_complete'])  # external BID/ASK is not an actual XTB spread

    def test_daily_loss_limit_blocks_new_entries_after_realized_loss(self):
        bars = [bar('2026-01-05T09:00:00'), bar('2026-01-05T10:00:00'),
                bar('2026-01-05T11:00:00', bid=97, ask=97.2, high=98, low=96),
                bar('2026-01-05T12:00:00', bid=97, ask=97.2)]
        signals = {0: {'direction': 'LONG', 'stop_loss': 98, 'take_profit': 105},
                   2: {'direction': 'LONG', 'stop_loss': 95, 'take_profit': 105}}
        result = simulate_portfolio(bars, signals, self.profile(), daily_loss_limit_r=0.5,
                                    slippage_bps_per_side=0.0, eod_close=False, weekend_close=False)
        self.assertEqual(len(result['trades']), 1)
        self.assertGreaterEqual(result['blocked_entries_daily_loss'], 1)

    def test_max_trades_per_day_is_enforced(self):
        bars = [bar(f'2026-01-05T{h:02d}:00:00', high=101, low=99) for h in range(9, 15)]
        signals = {0: {'direction': 'LONG', 'stop_loss': 90, 'take_profit': 100.5},
                   2: {'direction': 'LONG', 'stop_loss': 90, 'take_profit': 100.5},
                   4: {'direction': 'LONG', 'stop_loss': 90, 'take_profit': 100.5}}
        result = simulate_portfolio(bars, signals, self.profile(), max_trades_per_day=1,
                                    slippage_bps_per_side=0.0, eod_close=False, weekend_close=False)
        self.assertEqual(len(result['trades']), 1)
        self.assertGreaterEqual(result['blocked_entries_trade_limit'], 1)

    def test_eod_and_weekend_forced_closes(self):
        bars = [bar('2026-01-09T19:00:00'), bar('2026-01-09T20:00:00'),
                bar('2026-01-09T21:00:00'), bar('2026-01-12T08:00:00')]
        result = simulate_portfolio(bars, {0: {'direction': 'LONG', 'stop_loss': 90, 'take_profit': 120}},
                                    self.profile(), slippage_bps_per_side=0.0,
                                    eod_close=True, weekend_close=True,
                                    eod_close_hour=22, eod_close_minute=30,
                                    friday_close_hour=23, friday_close_minute=30)
        self.assertEqual(result['trades'][0]['exit_reason'], 'eod')
        self.assertEqual(result['trades'][0]['bars_held'], 2)

    def test_financing_is_applied_only_when_rollover_boundary_is_crossed(self):
        bars = [bar('2026-01-05T20:00:00', bid=100, ask=100.2),
                bar('2026-01-05T21:00:00', bid=100, ask=100.2),
                bar('2026-01-05T23:00:00', bid=100, ask=100.2),
                bar('2026-01-06T00:00:00', bid=100, ask=100.2)]
        result = simulate_portfolio(bars, {0: {'direction': 'LONG', 'stop_loss': 90, 'take_profit': 120}},
                                    self.profile(), max_bars=3, slippage_bps_per_side=0.0, cost_mode='included',
                                    eod_close=False, weekend_close=False, rollover_hour_utc=22)
        self.assertEqual(result['trades'][0]['rollover_count'], 1)
        self.assertGreater(result['trades'][0]['financing_cost'], 0)

    def test_missing_slippage_is_reported_as_incomplete_not_as_known_zero(self):
        bars = [bar('2026-01-05T10:00:00'), bar('2026-01-05T11:00:00')]
        result = simulate_portfolio(bars, {0: {'direction': 'LONG', 'stop_loss': 90, 'take_profit': 120}},
                                    self.profile(), cost_mode='included', eod_close=False, weekend_close=False)
        self.assertFalse(result['trades'][0]['costs_complete'])
        self.assertIsNone(result['trades'][0]['slippage_bps_per_side'])

    def test_cost_neutral_mode_uses_midpoint_and_disables_all_cost_components(self):
        bars = [bar('2026-01-05T10:00:00', bid=100, ask=102),
                bar('2026-01-05T11:00:00', bid=101, ask=103, high=104, low=100)]
        profile = {'commission_bps_per_side': 25.0,
                   'financing_daily_pct': {'long': -1.0, 'short': -1.0}}
        result = simulate_portfolio(
            bars, {0: {'direction': 'LONG', 'stop_loss': 98, 'take_profit': 110}},
            profile, cost_mode='disabled', eod_close=False, weekend_close=False,
        )
        trade = result['trades'][0]
        self.assertAlmostEqual(trade['entry_price'], 102.0)
        self.assertEqual(trade['commission_cost'], 0.0)
        self.assertEqual(trade['financing_cost'], 0.0)
        self.assertEqual(trade['slippage_bps_per_side'], 0.0)
        self.assertEqual(result['cost_mode'], 'disabled')
        self.assertFalse(result['costs_complete'])

    def test_explicit_slippage_does_not_make_external_spread_proxy_complete(self):
        bars = [bar('2026-01-05T10:00:00'), bar('2026-01-05T11:00:00')]
        result = simulate_portfolio(bars, {0: {'direction': 'LONG', 'stop_loss': 90, 'take_profit': 120}},
                                    self.profile(), slippage_bps_per_side=0.5, cost_mode='included',
                                    eod_close=False, weekend_close=False)
        self.assertFalse(result['costs_complete'])


if __name__ == '__main__':
    unittest.main()

class PortfolioEquityTests(unittest.TestCase):
    def test_equity_curve_compounds_net_r_at_configured_risk_percentage(self):
        bars = [bar('2026-01-05T10:00:00'), bar('2026-01-05T11:00:00', high=102, low=99)]
        result = simulate_portfolio(bars, {0: {'direction': 'LONG', 'stop_loss': 98, 'take_profit': 102}},
                                    PortfolioBacktestTests().profile(), slippage_bps_per_side=0.0,
                                    eod_close=False, weekend_close=False,
                                    initial_equity=1000, risk_per_trade_pct=1.0)
        self.assertAlmostEqual(result['equity_start'], 1000)
        self.assertGreater(result['equity_end'], 1000)
        self.assertAlmostEqual(result['trades'][0]['risk_budget'], 10.0)

class XtbProfileTests(unittest.TestCase):
    def test_xtb_profile_preserves_unknown_variable_spread_and_slippage(self):
        from backtest import load_xtb_cost_profile
        profile = load_xtb_cost_profile('EUR/USD')
        self.assertIsNone(profile['spread_bps'])
        self.assertIsNone(profile['slippage_bps_per_side'])
        self.assertEqual(profile['commission_bps_per_side'], 0.0)
        self.assertIn('long', profile['financing_daily_pct'])

class QuoteValidationTests(unittest.TestCase):
    def test_crossed_bid_ask_quotes_are_rejected(self):
        bars = [bar('2026-01-05T10:00:00'), bar('2026-01-05T11:00:00')]
        bars[0]['bid_open'] = 101.0
        with self.assertRaisesRegex(ValueError, 'crossed BID/ASK'):
            simulate_portfolio(bars, {}, PortfolioBacktestTests().profile())

    def test_non_monotonic_quote_timestamps_are_rejected(self):
        bars = [bar('2026-01-05T11:00:00'), bar('2026-01-05T10:00:00')]
        with self.assertRaisesRegex(ValueError, 'strictly increasing'):
            simulate_portfolio(bars, {}, PortfolioBacktestTests().profile())

class PortfolioBacktestAdapterTests(unittest.TestCase):
    def test_adapter_builds_next_bar_signals_and_defaults_to_cost_neutral(self):
        from unittest.mock import patch
        from backtest import run_portfolio_backtest
        bars = [bar('2026-01-05T09:00:00', bid=100, ask=100.2, high=101, low=99),
                bar('2026-01-05T10:00:00', bid=100, ask=100.2, high=101, low=99),
                bar('2026-01-05T11:00:00', bid=100, ask=100.2, high=103, low=99),
                bar('2026-01-05T12:00:00', bid=102, ask=102.2, high=103, low=101)]
        scored = (0.9, 0.1, {'price': 100.1, 'atr': 1.0, 'sma20': 100.0, 'rsi': 60.0})
        with patch('backtest._score_at_index', return_value=scored):
            result = run_portfolio_backtest(
                bars, 'EUR/USD', lookback=1, cooldown_bars=100, max_bars=10,
                eod_close=False, weekend_close=False, slippage_bps_per_side=None)
        self.assertEqual(result['signal_count'], 1)
        self.assertEqual(result['n_trades'], 1)
        self.assertEqual(result['trades'][0]['entry_index'], 2)
        self.assertEqual(result['slippage_status'], 'disabled_by_research_policy')
        self.assertEqual(result['cost_mode'], 'disabled')
        self.assertFalse(result['costs_complete'])

class PerSignalHoldingPeriodTests(unittest.TestCase):
    def test_signal_specific_max_holding_overrides_global_default(self):
        bars = [bar('2026-01-05T10:00:00'), bar('2026-01-05T11:00:00'),
                bar('2026-01-05T12:00:00'), bar('2026-01-05T13:00:00')]
        result = simulate_portfolio(
            bars, {0: {'direction': 'LONG', 'stop_loss': 90, 'take_profit': 120,
                       'max_holding_bars': 1}},
            PortfolioBacktestTests().profile(), max_bars=10,
            slippage_bps_per_side=0.0, eod_close=False, weekend_close=False,
        )
        self.assertEqual(result['trades'][0]['exit_reason'], 'max_holding')
        self.assertEqual(result['trades'][0]['bars_held'], 1)
