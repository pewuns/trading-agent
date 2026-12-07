import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from shadow_mode import (
    ShadowLedger, freeze_shadow_selection, run_shadow_cycle,
)
from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan, StrategySignal,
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


def snapshot_factory(bars, signal_indices=(2, 5, 8, 11)):
    signal_indices = set(signal_indices)
    def factory(index):
        bar = bars[index]
        ts = datetime.fromtimestamp(bar['timestamp'] + 3600, timezone.utc)
        mid = (bar['bid_close'] + bar['ask_close']) / 2
        return MarketSnapshot(
            'DAX', ts, '1h', mid,
            indicators={
                'adx': 32.0, 'atr_pct': 0.5, 'atr_pct_percentile': 0.5,
                'ema_slope_pct': 0.1, 'bb_width_percentile': 0.8,
            },
            features={'trend_score': 0.9},
            context={'signal': index in signal_indices},
        )
    return factory


class FixedStrategy:
    strategy_id = 'trend_candidate_v1'

    def generate_signal(self, snapshot, context):
        if not snapshot.context.get('signal'):
            return None
        return StrategySignal(
            snapshot.instrument, self.strategy_id, snapshot.timestamp,
            Direction.LONG, 0.8, snapshot.price,
            PositionPlan(snapshot.price - 2, snapshot.price + 2,
                         context.risk_fraction, max_holding_bars=2),
            metadata={'atr': 0.5},
        )

    def manage_position(self, position, snapshot, context):
        return ExitDecision(ExitAction.HOLD, 'hold_in_shadow')


def freeze_manifest(selections, strategy_ids, **kwargs):
    kwargs.setdefault('activation_after_bar_timestamp',
                      datetime.fromtimestamp(quote_bar(0)['timestamp'], timezone.utc).isoformat())
    return freeze_shadow_selection(selections, strategy_ids, **kwargs)


class ShadowModeTests(unittest.TestCase):
    def setUp(self):
        self.bars = [quote_bar(i) for i in range(20)]
        self.costs = {
            'commission_bps_per_side': 0.0,
            'financing_daily_pct': {'long': 0.0, 'short': 0.0},
            'spread_is_broker_actual': False,
            'quote_source': 'Dukascopy test BID/ASK proxy',
        }

    def test_h1_and_m15_strategy_sets_have_distinct_immutable_ids(self):
        from scripts.run_strategy_shadow import build_strategies
        h1_ids = {item.strategy_id for item in build_strategies('DAX', '1h')}
        m15_ids = {item.strategy_id for item in build_strategies('DAX', '15m')}
        self.assertEqual(h1_ids, {'current_available_inputs_proxy_v1', 'trend_pullback_v1'})
        self.assertEqual(m15_ids, {'current_available_inputs_proxy_m15_v1',
                                   'trend_pullback_m15_v1', 'mean_reversion_trend_m15_v1'})

    def test_freeze_selection_requires_three_stable_approved_folds(self):
        selections = [
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
            {'market_regime': 'RANGE', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'PROVISIONAL_COSTS_INCOMPLETE'},
        ]
        manifest = freeze_manifest(selections, ['trend_candidate_v1'])
        self.assertEqual(manifest['selection_by_regime']['TREND'], 'trend_candidate_v1')
        self.assertIsNone(manifest['selection_by_regime']['RANGE'])
        self.assertFalse(manifest['deployment_eligible'])

    def test_freeze_selection_cli_emits_manifest_accepted_by_shadow_runner(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / 'summary.json'
            manifest_path = Path(directory) / 'selection.json'
            report = {
                'DAX': {
                    'strategy_definitions': [{'strategy_id': 'trend_candidate_v1'}],
                    'cost_mode': 'disabled',
                    'data': {'last_timestamp_utc': datetime.fromtimestamp(
                        self.bars[0]['timestamp'], timezone.utc).isoformat()},
                    'selections': [
                        {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                         'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True}
                        for _ in range(3)
                    ],
                }
            }
            report_path.write_text(json.dumps(report), encoding='utf-8')
            script = Path(__file__).resolve().parents[1] / 'scripts' / 'freeze_shadow_selection.py'
            completed = subprocess.run(
                [sys.executable, str(script), '--report', str(report_path),
                 '--instrument', 'DAX', '--output', str(manifest_path)],
                capture_output=True, text=True, check=True,
            )
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            self.assertIn('source_report_sha256', manifest)
            result = run_shadow_cycle(
                self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars),
                self.costs, manifest, Path(directory) / 'shadow.jsonl',
                cycle_id='manifest-cli', execution_options={
                    'slippage_bps_per_side': 0.0, 'eod_close': False,
                    'weekend_close': False,
                },
            )
            self.assertEqual(result['selection_by_regime']['TREND'], 'trend_candidate_v1')
            self.assertFalse(result['deployment_eligible'])

    def test_freeze_cli_accepts_h1_nested_regime_selector_report(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / 'summary.json'
            manifest_path = Path(directory) / 'selection.json'
            activation = datetime.fromtimestamp(
                self.bars[0]['timestamp'], timezone.utc).isoformat()
            report = {
                'DAX': {
                    'strategy_definitions': [{'strategy_id': 'trend_candidate_v1'}],
                    'cost_mode': 'disabled',
                    'data': {'last_timestamp_utc': activation},
                    'regime_selector': {'selections': [
                        {'market_regime': 'TREND', 'selection_status': 'NO_STRATEGY',
                         'costs_complete': False, 'oos_strategy_id': None,
                         'selection': {'decision': 'NO_STRATEGY',
                                       'selected_strategy_id': None}}
                        for _ in range(3)
                    ]},
                }
            }
            report_path.write_text(json.dumps(report), encoding='utf-8')
            script = Path(__file__).resolve().parents[1] / 'scripts' / 'freeze_shadow_selection.py'
            subprocess.run(
                [sys.executable, str(script), '--report', str(report_path),
                 '--instrument', 'DAX', '--output', str(manifest_path)],
                capture_output=True, text=True, check=True,
            )
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            self.assertEqual(manifest['activation_after_bar_timestamp'], activation)
            self.assertIsNone(manifest['selection_by_regime']['TREND'])

    def test_freeze_selection_returns_no_strategy_when_history_is_unstable(self):
        selections = [
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED'},
            {'market_regime': 'TREND', 'oos_strategy_id': None,
             'selection_status': 'NO_STRATEGY', 'costs_complete': False},
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED'},
        ]
        manifest = freeze_manifest(selections, ['trend_candidate_v1'],
                                           min_selection_ratio=0.75)
        self.assertIsNone(manifest['selection_by_regime']['TREND'])

    def test_no_strategy_selection_records_regimes_but_creates_no_signals_or_trades(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run_shadow_cycle(
                self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars),
                self.costs, freeze_manifest([], ['trend_candidate_v1']), Path(directory) / 'shadow.jsonl',
                cycle_id='cycle-no-strategy',
            )
            self.assertEqual(result['signal_count'], 0)
            self.assertEqual(result['trade_count'], 0)
            self.assertFalse(result['execution_enabled'])
            self.assertFalse(result['notifications_enabled'])
            self.assertFalse(result['deployment_eligible'])
            self.assertEqual(result['latest_regime'], 'TREND')
            self.assertGreater(result['events_appended'], 0)

    def test_shadow_only_simulates_bars_after_frozen_activation_timestamp(self):
        activation = datetime.fromtimestamp(self.bars[9]['timestamp'], timezone.utc).isoformat()
        manifest = freeze_manifest([
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True}
            for _ in range(3)
        ], ['trend_candidate_v1'], activation_after_bar_timestamp=activation)
        with tempfile.TemporaryDirectory() as directory:
            result = run_shadow_cycle(
                self.bars, 'DAX', [FixedStrategy()],
                snapshot_factory(self.bars, (2, 5, 8, 11)),
                self.costs, manifest, Path(directory) / 'shadow.jsonl',
                cycle_id='forward-only',
                execution_options={'slippage_bps_per_side': 0.0,
                                   'eod_close': False, 'weekend_close': False},
            )
            events = [json.loads(line) for line in
                      (Path(directory) / 'shadow.jsonl').read_text().splitlines()]
            signals = [event for event in events if event['event_type'] == 'SHADOW_SIGNAL']
            self.assertEqual(len(signals), 1)
            self.assertEqual(signals[0]['signal_timestamp'],
                             datetime.fromtimestamp(self.bars[11]['timestamp'] + 3600,
                                                     timezone.utc).isoformat())
            self.assertEqual(result['signal_count'], 1)
            self.assertGreater(result['trade_count'], 0)

    def test_risk_layer_blocks_overlapping_same_strategy_candidate_but_keeps_later_signal(self):
        rows = [
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED_COSTS_DISABLED',
             'costs_complete': False}
            for _ in range(3)
        ]
        manifest = freeze_manifest(rows, ['trend_candidate_v1'], cost_mode='disabled')
        with tempfile.TemporaryDirectory() as directory:
            result = run_shadow_cycle(
                self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars, (2, 3, 5)),
                {}, manifest, Path(directory) / 'shadow.jsonl', cycle_id='risk-gate',
                execution_options={'eod_close': False, 'weekend_close': False},
            )
            self.assertEqual(result['backtest']['strategies']['trend_candidate_v1']['candidate_trade_count'], 3)
            self.assertEqual(result['trade_count'], 2)
            self.assertEqual(result['risk_layer']['blocked_trades'][0]['risk_block_reason'],
                             'strategy_position_already_open')

    def test_shadow_uses_midpoint_and_disables_supplied_broker_costs(self):
        rows = [
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED_COSTS_DISABLED',
             'costs_complete': False}
            for _ in range(3)
        ]
        manifest = freeze_manifest(rows, ['trend_candidate_v1'], cost_mode='disabled')
        expensive_profile = {
            'commission_bps_per_side': 50.0,
            'financing_daily_pct': {'long': -2.0, 'short': -2.0},
            'spread_is_broker_actual': True,
        }
        with tempfile.TemporaryDirectory() as directory:
            result = run_shadow_cycle(
                self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars, (2,)),
                expensive_profile, manifest, Path(directory) / 'shadow.jsonl',
                cycle_id='cost-neutral',
                execution_options={'eod_close': False, 'weekend_close': False},
            )
            self.assertEqual(result['cost_mode'], 'disabled')
            self.assertFalse(result['costs_applied'])
            self.assertGreater(result['trade_count'], 0)
            trade = result['closed_trades'][0]
            self.assertAlmostEqual(trade['entry_price'], 100.0)
            self.assertEqual(trade['commission_cost'], 0.0)
            self.assertEqual(trade['financing_cost'], 0.0)
            self.assertEqual(trade['slippage_bps_per_side'], 0.0)
            self.assertFalse(trade['costs_complete'])
            self.assertEqual(result['risk_layer']['risk_per_trade_pct'], 1.0)
            self.assertEqual(result['risk_layer']['max_daily_loss_pct'], 3.0)

    def test_selected_strategy_generates_shadow_signals_and_closed_trade_events(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run_shadow_cycle(
                self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars),
                self.costs, freeze_manifest([
                    {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                     'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                    {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                     'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                    {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                     'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                ], ['trend_candidate_v1']),
                Path(directory) / 'shadow.jsonl',
                cycle_id='cycle-selected',
                execution_options={'slippage_bps_per_side': 0.0,
                                   'eod_close': False, 'weekend_close': False},
            )
            self.assertGreater(result['signal_count'], 0)
            self.assertGreater(result['trade_count'], 0)
            self.assertEqual(result['latest_regime'], 'TREND')
            events = [json.loads(line) for line in
                      (Path(directory) / 'shadow.jsonl').read_text().splitlines()]
            self.assertTrue(any(event['event_type'] == 'SHADOW_SIGNAL' for event in events))
            self.assertTrue(any(event['event_type'] == 'SHADOW_TRADE_CLOSED' for event in events))
            self.assertTrue(all(event['execution_enabled'] is False for event in events))

    def test_repeated_cycle_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'shadow.jsonl'
            args = (self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars),
                    self.costs, freeze_manifest([
                        {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                         'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                        {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                         'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                        {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                         'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                    ], ['trend_candidate_v1']), path)
            first = run_shadow_cycle(*args, cycle_id='same-cycle',
                                     execution_options={'slippage_bps_per_side': 0.0,
                                                        'eod_close': False, 'weekend_close': False})
            second = run_shadow_cycle(*args, cycle_id='same-cycle',
                                      execution_options={'slippage_bps_per_side': 0.0,
                                                         'eod_close': False, 'weekend_close': False})
            self.assertGreater(first['events_appended'], 0)
            self.assertEqual(second['events_appended'], 0)
            self.assertEqual(first['ledger_event_count'], second['ledger_event_count'])

    def test_ledger_rejects_conflicting_duplicate_event_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = ShadowLedger(Path(directory) / 'shadow.jsonl')
            first = {'event_id': 'fixed-id', 'event_type': 'SHADOW_CYCLE',
                     'execution_enabled': False, 'count': 1}
            ledger.append_events([first])
            changed = dict(first, count=2)
            with self.assertRaisesRegex(ValueError, 'conflicting shadow event id'):
                ledger.append_events([changed])

    def test_ledger_refuses_any_event_that_enables_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = ShadowLedger(Path(directory) / 'shadow.jsonl')
            with self.assertRaisesRegex(ValueError, 'execution enabled'):
                ledger.append_events([{
                    'event_id': 'unsafe', 'event_type': 'SHADOW_SIGNAL',
                    'execution_enabled': True,
                }])

    def test_shadow_ignores_supplied_cost_profile_changes_when_costs_are_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'shadow.jsonl'
            manifest = freeze_manifest([], ['trend_candidate_v1'])
            first = run_shadow_cycle(self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars),
                                     self.costs, manifest, path, cycle_id='initial')
            changed_costs = dict(self.costs, commission_bps_per_side=25.0,
                                 financing_daily_pct={'long': -3.0, 'short': -3.0})
            second = run_shadow_cycle(self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars),
                                      changed_costs, manifest, path, cycle_id='same-neutral-costs')
            self.assertEqual(first['execution_sha256'], second['execution_sha256'])
            self.assertEqual(second['cost_mode'], 'disabled')
            self.assertFalse(second['costs_applied'])

    def test_ledger_rejects_corrupted_existing_jsonl(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'shadow.jsonl'
            path.write_text('{broken json\\n')
            with self.assertRaisesRegex(ValueError, 'corrupt'):
                ShadowLedger(path).append_events([])

    def test_shadow_refuses_end_of_data_liquidation_override(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'must preserve open positions'):
                run_shadow_cycle(
                    self.bars, 'DAX', [FixedStrategy()], snapshot_factory(self.bars),
                    self.costs, freeze_manifest([], ['trend_candidate_v1']),
                    Path(directory) / 'shadow.jsonl',
                    execution_options={'close_at_end_of_data': True},
                )

    def test_raw_unfrozen_selection_map_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'frozen selection manifest'):
                run_shadow_cycle(self.bars, 'DAX', [FixedStrategy()],
                                 snapshot_factory(self.bars), self.costs,
                                 {'TREND': 'trend_candidate_v1'},
                                 Path(directory) / 'shadow.jsonl')

    def test_selection_without_explicit_cost_completeness_is_not_frozen(self):
        rows = [
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
            {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
             'selection_status': 'RESEARCH_SELECTED'},
        ]
        manifest = freeze_manifest(rows, ['trend_candidate_v1'])
        self.assertIsNone(manifest['selection_by_regime']['TREND'])

    def test_tampered_frozen_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = freeze_manifest([], ['trend_candidate_v1'])
            manifest['selection_by_regime']['TREND'] = 'trend_candidate_v1'
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                run_shadow_cycle(self.bars, 'DAX', [FixedStrategy()],
                                 snapshot_factory(self.bars), self.costs, manifest,
                                 Path(directory) / 'shadow.jsonl')

    def test_open_shadow_positions_are_reported_but_never_executed(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run_shadow_cycle(
                self.bars[:4], 'DAX', [FixedStrategy()], snapshot_factory(self.bars[:4], (2,)),
                self.costs, freeze_manifest([
                    {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                     'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                    {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                     'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                    {'market_regime': 'TREND', 'oos_strategy_id': 'trend_candidate_v1',
                     'selection_status': 'RESEARCH_SELECTED', 'costs_complete': True},
                ], ['trend_candidate_v1']),
                Path(directory) / 'shadow.jsonl', cycle_id='open-position',
                execution_options={'slippage_bps_per_side': 0.0,
                                   'eod_close': False, 'weekend_close': False},
            )
            self.assertEqual(result['latest_regime'], 'TREND')
            self.assertGreater(result['signal_count'], 0)
            self.assertEqual(result['trade_count'], 0)
            self.assertEqual(result['open_position_count'], 1)
            self.assertFalse(result['execution_enabled'])


if __name__ == '__main__':
    unittest.main()
