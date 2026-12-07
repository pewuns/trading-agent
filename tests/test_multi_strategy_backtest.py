import unittest
from datetime import datetime, timezone

from multi_strategy_backtest import (
    run_multi_strategy_backtest, run_multi_strategy_walk_forward,
)
from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan,
    PositionState, StrategySignal,
)


def quote_bar(index, price=100.0):
    ts = datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp() + index * 3600
    return {
        'timestamp': ts,
        'bid_open': price - 0.1, 'bid_high': price + 0.5,
        'bid_low': price - 0.5, 'bid_close': price,
        'ask_open': price + 0.1, 'ask_high': price + 0.7,
        'ask_low': price - 0.3, 'ask_close': price + 0.2,
    }


class FixedStrategy:
    def __init__(self, strategy_id, direction=Direction.LONG, max_hold=2):
        self.strategy_id = strategy_id
        self.direction = direction
        self.max_hold = max_hold

    def generate_signal(self, snapshot, context):
        if snapshot.context.get('signal', False):
            if self.direction == Direction.LONG:
                stop, target = snapshot.price - 2, snapshot.price + 2
            else:
                stop, target = snapshot.price + 2, snapshot.price - 2
            return StrategySignal(
                snapshot.instrument, self.strategy_id, snapshot.timestamp,
                self.direction, 0.75, snapshot.price,
                PositionPlan(stop, target, context.risk_fraction, self.max_hold),
            )
        return None

    def manage_position(self, position, snapshot, context):
        return ExitDecision(ExitAction.HOLD, 'test_hold')


def snapshots_for(bars, instrument='DAX', signal_indices=(0, 3, 6, 9)):
    signal_indices = set(signal_indices)
    def factory(index):
        ts = datetime.fromtimestamp(bars[index]['timestamp'] + 3600, timezone.utc)
        mid = (bars[index]['bid_close'] + bars[index]['ask_close']) / 2
        return MarketSnapshot(
            instrument, ts, '1h', mid,
            indicators={'open': mid, 'high': mid + 0.5, 'low': mid - 0.5,
                        'close': mid},
            context={'signal': index in signal_indices},
        )
    return factory


class MultiStrategyBacktestTests(unittest.TestCase):
    def setUp(self):
        self.bars = [quote_bar(i) for i in range(24)]
        self.profile = {
            'commission_bps_per_side': 0.0,
            'financing_daily_pct': {'long': 0.0, 'short': 0.0},
            'spread_is_broker_actual': False,
            'quote_source': 'test BID/ASK',
        }

    def test_strategies_run_independently_on_identical_quote_data(self):
        strategies = [FixedStrategy('candidate_a'), FixedStrategy('candidate_b', Direction.SHORT)]
        results = run_multi_strategy_backtest(
            self.bars, 'DAX', strategies, snapshots_for(self.bars), self.profile,
            start_index=0, stop_index=len(self.bars), cooldown_bars=3,
            execution_options={'slippage_bps_per_side': 0.0,
                              'eod_close': False, 'weekend_close': False},
        )
        self.assertEqual(set(results['strategies']), {'candidate_a', 'candidate_b'})
        self.assertEqual(results['shared_data']['bars_evaluated'], len(self.bars))
        self.assertEqual(results['strategies']['candidate_a']['n_trades'],
                         results['strategies']['candidate_b']['n_trades'])
        self.assertEqual(results['strategies']['candidate_a']['cost_assumptions'],
                         results['strategies']['candidate_b']['cost_assumptions'])

    def test_strategy_daily_trade_limit_overrides_shared_engine_default(self):
        class OneTradePerDay(FixedStrategy):
            max_daily_trades = 1

        strategy = OneTradePerDay('one_trade_day', max_hold=1)
        result = run_multi_strategy_backtest(
            self.bars, 'DAX', [strategy], snapshots_for(self.bars, signal_indices=(0, 3, 6, 9)),
            self.profile, execution_options={'slippage_bps_per_side': 0.0,
                                              'max_trades_per_day': 3,
                                              'eod_close': False, 'weekend_close': False},
        )
        self.assertEqual(result['strategies']['one_trade_day']['n_trades'], 1)
        self.assertGreater(result['strategies']['one_trade_day']['blocked_entries_trade_limit'], 0)

    def test_backtest_trades_are_attributed_to_point_in_time_market_regime(self):
        def regime_snapshots(index):
            base = snapshots_for(self.bars, signal_indices=(0,))(index)
            indicators = {'adx': 30.0, 'atr_pct': 0.5, 'atr_pct_percentile': 0.5,
                          'ema_slope_pct': 0.1}
            from strategies.interface import MarketSnapshot
            return MarketSnapshot(base.instrument, base.timestamp, base.timeframe, base.price,
                                  indicators=indicators, features={'trend_score': 0.9},
                                  context=base.context)
        result = run_multi_strategy_backtest(
            self.bars, 'DAX', [FixedStrategy('regime_attributed', max_hold=1)],
            regime_snapshots, self.profile,
            execution_options={'slippage_bps_per_side': 0.0, 'eod_close': False,
                               'weekend_close': False},
        )
        trade = result['strategies']['regime_attributed']['trades'][0]
        self.assertEqual(trade['market_regime'], 'TREND')
        self.assertEqual(result['strategies']['regime_attributed']['market_regime_trade_counts'],
                         {'TREND': 1})

    def test_strategy_specific_max_holding_period_is_respected(self):
        strategy = FixedStrategy('short_hold', max_hold=1)
        results = run_multi_strategy_backtest(
            self.bars, 'DAX', [strategy], snapshots_for(self.bars, signal_indices=(0,)),
            self.profile, execution_options={'slippage_bps_per_side': 0.0,
                                              'eod_close': False, 'weekend_close': False},
        )
        trade = results['strategies']['short_hold']['trades'][0]
        self.assertEqual(trade['exit_reason'], 'max_holding')
        self.assertEqual(trade['bars_held'], 1)

    def test_strategy_manage_position_can_close_before_bracket_or_timeout(self):
        class EarlyExitStrategy(FixedStrategy):
            def manage_position(self, position, snapshot, context):
                if position.bars_held == 1:
                    return ExitDecision(ExitAction.CLOSE, 'strategy_exit')
                return ExitDecision(ExitAction.HOLD, 'keep')

        strategy = EarlyExitStrategy('early_exit', max_hold=10)
        result = run_multi_strategy_backtest(
            self.bars, 'DAX', [strategy], snapshots_for(self.bars, signal_indices=(0,)),
            self.profile, execution_options={'slippage_bps_per_side': 0.0,
                                              'eod_close': False, 'weekend_close': False},
        )
        trade = result['strategies']['early_exit']['trades'][0]
        self.assertEqual(trade['exit_reason'], 'strategy_exit')
        self.assertEqual(trade['bars_held'], 1)

    def test_rejects_duplicate_strategy_ids(self):
        with self.assertRaisesRegex(ValueError, 'unique'):
            run_multi_strategy_backtest(
                self.bars, 'DAX', [FixedStrategy('same'), FixedStrategy('same')],
                snapshots_for(self.bars), self.profile,
            )

    def test_walk_forward_uses_same_oos_fold_boundaries_for_every_strategy(self):
        strategies = [FixedStrategy('candidate_a'), FixedStrategy('candidate_b')]
        result = run_multi_strategy_walk_forward(
            self.bars, 'DAX', strategies, snapshots_for(self.bars), self.profile,
            train_size=6, validation_size=3, test_size=4, step=4,
            embargo_bars=1, execution_options={'slippage_bps_per_side': 0.0,
                                                'eod_close': False, 'weekend_close': False},
        )
        self.assertGreaterEqual(len(result['folds']), 2)
        for fold in result['folds']:
            self.assertEqual(set(fold['strategies']), {'candidate_a', 'candidate_b'})
            self.assertEqual(
                fold['strategies']['candidate_a']['n_trades'],
                fold['strategies']['candidate_b']['n_trades'],
            )
        self.assertEqual(result['summary']['candidate_a']['folds_evaluated'],
                         result['summary']['candidate_b']['folds_evaluated'])

    def test_walk_forward_attaches_integrated_robustness_diagnostics(self):
        result = run_multi_strategy_walk_forward(
            self.bars, 'DAX', [FixedStrategy('robust_candidate')],
            snapshots_for(self.bars, signal_indices=range(len(self.bars))),
            self.profile, train_size=6, validation_size=3, test_size=4, step=4,
            embargo_bars=1, execution_options={'slippage_bps_per_side': 0.0,
                                                'eod_close': False, 'weekend_close': False},
        )
        robustness = result['robustness']['robust_candidate']
        self.assertIn('wfe', robustness)
        self.assertEqual(robustness['monte_carlo']['iterations'], 1000)
        self.assertIn('plateau', robustness)
        self.assertEqual(robustness['plateau']['status'], 'COMPLETED')
        self.assertGreater(robustness['plateau']['evaluated_folds'], 0)
        self.assertTrue(result['methodology']['timestamp_integrity']['pass'])
        self.assertTrue(result['methodology']['dst_session_checks']['pass'])
        self.assertNotEqual(robustness['critic']['verdict'], 'PASS')
        self.assertIn('execution_costs_incomplete', robustness['critic']['reasons'])

    def test_no_future_bar_can_be_used_to_generate_a_signal(self):
        class FutureLookingStrategy(FixedStrategy):
            def generate_signal(self, snapshot, context):
                if snapshot.context.get('future_data'):
                    raise AssertionError('snapshot exposed future data')
                return None
        result = run_multi_strategy_backtest(
            self.bars, 'DAX', [FutureLookingStrategy('no_future')],
            snapshots_for(self.bars), self.profile,
        )
        self.assertEqual(result['strategies']['no_future']['n_trades'], 0)


if __name__ == '__main__':
    unittest.main()

class StrategySelectorTests(unittest.TestCase):
    def setUp(self):
        self.bars = [quote_bar(i) for i in range(24)]
        self.profile = {'commission_bps_per_side': 0.0,
                        'financing_daily_pct': {'long': 0.0, 'short': 0.0},
                        'spread_is_broker_actual': False}

    def test_selector_returns_no_strategy_when_costs_are_incomplete(self):
        from strategy_selector import select_strategy_for_instrument
        result = select_strategy_for_instrument('DAX', {
            'candidate': {'n_trades': 100, 'folds_evaluated': 4, 'folds_with_trades': 4,
                          'positive_folds': 4, 'expectancy_r': 0.3,
                          'expectancy_std_r': 0.5, 'max_drawdown_r': 5,
                          'costs_complete': False},
        }, require_complete_costs=True)
        self.assertIsNone(result['selected_strategy_id'])
        self.assertEqual(result['decision'], 'NO_STRATEGY')
        self.assertIn('incomplete_costs', result['rejected_candidates']['candidate'])

    def test_selector_defaults_to_cost_neutral_research_only_selection(self):
        from strategy_selector import select_strategy_for_instrument
        result = select_strategy_for_instrument('DAX', {
            'gross_candidate': {
                'n_trades': 100, 'folds_evaluated': 4, 'folds_with_trades': 4,
                'positive_folds': 4, 'expectancy_r': 0.3,
                'fold_expectancy_std_r': 0.05, 'max_drawdown_r': 5,
                'costs_complete': False,
            },
        })
        self.assertEqual(result['decision'], 'SELECTED')
        self.assertEqual(result['selection_status'], 'RESEARCH_SELECTED_COSTS_DISABLED')
        self.assertFalse(result['costs_complete'])
        self.assertFalse(result['deployment_eligible'])

    def test_selector_can_require_regime_specific_wfe_robustness(self):
        from strategy_selector import select_strategy_for_instrument
        strong = {'n_trades': 100, 'folds_evaluated': 4, 'folds_with_trades': 4,
                  'positive_folds': 4, 'expectancy_r': 0.6,
                  'fold_expectancy_std_r': 0.1, 'max_drawdown_r': 8,
                  'costs_complete': True, 'wfe_pass_ratio': 0.25,
                  'wfe_eligible_folds': 4}
        result = select_strategy_for_instrument('DAX', {'candidate': strong},
                                                min_wfe_pass_ratio=0.50)
        self.assertEqual(result['decision'], 'NO_STRATEGY')
        self.assertIn('wfe_robustness_below_threshold',
                      result['rejected_candidates']['candidate'])

    def test_selector_requires_more_than_half_of_eligible_wfe_folds_to_pass(self):
        from strategy_selector import select_strategy_for_instrument
        strong = {'n_trades': 100, 'folds_evaluated': 4, 'folds_with_trades': 4,
                  'positive_folds': 4, 'expectancy_r': 0.6,
                  'fold_expectancy_std_r': 0.1, 'max_drawdown_r': 8,
                  'costs_complete': True, 'wfe_pass_ratio': 0.50,
                  'wfe_eligible_folds': 4}
        result = select_strategy_for_instrument('DAX', {'candidate': strong},
                                                min_wfe_pass_ratio=0.50)
        self.assertIn('wfe_robustness_below_threshold',
                      result['rejected_candidates']['candidate'])

    def test_selector_requires_enough_regime_specific_wfe_folds(self):
        from strategy_selector import select_strategy_for_instrument
        strong = {'n_trades': 100, 'folds_evaluated': 4, 'folds_with_trades': 4,
                  'positive_folds': 4, 'expectancy_r': 0.6,
                  'fold_expectancy_std_r': 0.1, 'max_drawdown_r': 8,
                  'costs_complete': True, 'wfe_pass_ratio': 1.0,
                  'wfe_eligible_folds': 2}
        result = select_strategy_for_instrument('DAX', {'candidate': strong},
                                                min_wfe_pass_ratio=0.50)
        self.assertEqual(result['decision'], 'NO_STRATEGY')
        self.assertIn('insufficient_wfe_coverage',
                      result['rejected_candidates']['candidate'])

    def test_selector_uses_student_t_critical_value_for_small_fold_counts(self):
        from strategy_selector import _confidence_multiplier
        self.assertAlmostEqual(_confidence_multiplier(3, None), 2.920)
        self.assertAlmostEqual(_confidence_multiplier(16, None), 1.753)

    def test_selector_requires_positive_conservative_expectancy_and_stability(self):
        from strategy_selector import select_strategy_for_instrument
        result = select_strategy_for_instrument('GOLD', {
            'weak': {'n_trades': 80, 'folds_evaluated': 4, 'folds_with_trades': 4,
                     'positive_folds': 3, 'expectancy_r': 0.05,
                     'expectancy_std_r': 0.8, 'max_drawdown_r': 8,
                     'costs_complete': True},
            'robust': {'n_trades': 120, 'folds_evaluated': 4, 'folds_with_trades': 4,
                       'positive_folds': 4, 'expectancy_r': 0.6,
                       'expectancy_std_r': 0.2, 'max_drawdown_r': 8,
                       'costs_complete': True},
        })
        self.assertEqual(result['selected_strategy_id'], 'robust')

    def test_selector_requires_minimum_sample_and_fold_coverage(self):
        from strategy_selector import select_strategy_for_instrument
        result = select_strategy_for_instrument('BTC', {
            'small_sample': {'n_trades': 12, 'folds_evaluated': 4, 'folds_with_trades': 2,
                             'positive_folds': 2, 'expectancy_r': 1.0,
                             'expectancy_std_r': 0.1, 'max_drawdown_r': 2,
                             'costs_complete': True},
        })
        self.assertIsNone(result['selected_strategy_id'])
        self.assertIn('insufficient_trades', result['rejected_candidates']['small_sample'])

    def test_selector_rejects_overlapping_oos_test_windows(self):
        from multi_strategy_backtest import run_strategy_selector_walk_forward
        with self.assertRaisesRegex(ValueError, 'step >= test_size'):
            run_strategy_selector_walk_forward(
                self.bars, 'DAX', [FixedStrategy('candidate')], snapshots_for(self.bars),
                self.profile, train_size=6, validation_size=3, test_size=4, step=3,
            )

    def test_empty_selected_oos_summary_does_not_claim_costs_complete(self):
        from multi_strategy_backtest import _summarize_strategy_folds
        result = _summarize_strategy_folds([])
        self.assertFalse(result['costs_complete'])
        self.assertEqual(result['n_trades'], 0)

    def test_walk_forward_records_regime_specific_is_oos_metrics_and_prior_wfe(self):
        from multi_strategy_backtest import run_strategy_selector_walk_forward
        def regime_snapshots(index):
            base = snapshots_for(self.bars, signal_indices=(0, 3, 6, 9))(index)
            from strategies.interface import MarketSnapshot
            return MarketSnapshot(base.instrument, base.timestamp, base.timeframe, base.price,
                                  indicators={'adx': 32.0, 'atr_pct': 0.5,
                                              'atr_pct_percentile': 0.5,
                                              'ema_slope_pct': 0.1},
                                  features={'trend_score': 0.9}, context=base.context)
        result = run_strategy_selector_walk_forward(
            self.bars, 'DAX', [FixedStrategy('candidate')], regime_snapshots, self.profile,
            train_size=6, validation_size=3, test_size=4, step=4, embargo_bars=1,
            execution_options={'slippage_bps_per_side': 0.0, 'eod_close': False,
                               'weekend_close': False},
            selector_options={'require_complete_costs': False},
        )
        self.assertIn('regime_metrics', result['candidate_report']['folds'][0])
        self.assertIn('TREND', result['candidate_report']['folds'][0]['regime_metrics']['candidate'])
        self.assertEqual(result['regime_history'][0]['market_regime'], 'TREND')
        self.assertTrue(result['methodology']['prior_candidate_trades_filtered_to_same_regime'])
        self.assertEqual(set(result['selections'][0]['selection_history_regime_trade_counts']), {'candidate'})
        self.assertFalse(result['methodology']['deployment_eligible'])

    def test_sequential_selector_has_no_strategy_on_first_fold_and_uses_prior_folds_only(self):
        from multi_strategy_backtest import run_strategy_selector_walk_forward
        result = run_strategy_selector_walk_forward(
            self.bars, 'DAX', [FixedStrategy('candidate_a')], snapshots_for(self.bars), self.profile,
            train_size=6, validation_size=3, test_size=4, step=4,
            embargo_bars=1,
            execution_options={'slippage_bps_per_side': None, 'eod_close': False,
                               'weekend_close': False},
        )
        self.assertGreaterEqual(len(result['selections']), 2)
        first = result['selections'][0]
        self.assertEqual(first['selection']['decision'], 'NO_STRATEGY')
        self.assertEqual(first['selection_history_folds'], [])
        second = result['selections'][1]
        self.assertEqual(second['selection_history_folds'], [first['fold']])
        self.assertIsNone(second['oos_strategy_id'])


    def test_drawdown_resets_between_independent_walk_forward_folds(self):
        from multi_strategy_backtest import _summarize_strategy_folds
        result = _summarize_strategy_folds([
            (1, {'trades': [{'net_r': 10.0}, {'net_r': -5.0}],
                 'equity_end': 1050.0, 'max_drawdown_r': 12.0,
                 'costs_complete': False}),
            (2, {'trades': [{'net_r': -5.0}], 'equity_end': 950.0,
                 'max_drawdown_r': 5.0, 'costs_complete': False}),
        ])
        # Each fold starts from reset equity. The 5R drawdown in fold 1
        # must not compound with the 5R drawdown in fold 2.
        self.assertEqual(result['max_drawdown_r'], 5.0)
        self.assertEqual(result['max_fold_drawdown_r'], 5.0)
