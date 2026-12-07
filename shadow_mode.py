"""Isolated, append-only shadow evaluation for frozen regime-selected strategies.

This module is deliberately separate from agent.py's legacy SHADOW mode. It
never imports broker clients, sends notifications, changes live configuration,
or creates real orders. It replays closed BID/ASK bars through the shared
portfolio simulator and persists idempotent hypothetical events only.
"""
from __future__ import annotations

import fcntl
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
from datetime import datetime, timezone
from typing import Iterable, Mapping

from market_regime_selector import (
    REGIMES, SELECTABLE_REGIMES, RegimeHysteresis, RegimeThresholds,
    classify_market_regime,
)
from backtest_engine import midpoint_execution_bars, simulate_portfolio
from simulation_risk_layer import apply_simulated_risk_layer
from strategies.interface import Direction, MarketSnapshot, PositionState, StrategyContext, StrategySignal


_APPROVED_SELECTION_STATUSES = frozenset({'RESEARCH_SELECTED'})


def _canonical_hash(value) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(',', ':'), default=str)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _json_safe(value):
    from datetime import datetime
    from enum import Enum
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return _utc_iso(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _utc_iso(value) -> str:
    from datetime import datetime, timezone
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('timestamp must be timezone-aware')
        return value.astimezone(timezone.utc).isoformat()
    return datetime.fromtimestamp(float(value), timezone.utc).isoformat()


def freeze_shadow_selection(
    selections: Iterable[Mapping], strategy_ids: Iterable[str], *,
    min_folds: int = 3, min_selection_ratio: float = 0.75,
    activation_after_bar_timestamp: str, cost_mode: str = 'disabled',
) -> dict:
    """Freeze a stable Stage-5 map from prior research selections.

    In cost-disabled mode, only RESEARCH_SELECTED_COSTS_DISABLED rows qualify;
    cost-complete rows may also be used. NO_STRATEGY and provisional folds remain
    in the denominator. The manifest is always research-only.
    """
    if cost_mode not in ('included', 'disabled'):
        raise ValueError("cost_mode must be 'included' or 'disabled'")
    if not isinstance(min_folds, int) or min_folds < 3:
        raise ValueError('min_folds must be at least three')
    ratio = float(min_selection_ratio)
    if not math.isfinite(ratio) or not 0.5 < ratio <= 1:
        raise ValueError('min_selection_ratio must be greater than 0.5 and at most 1')
    if not isinstance(activation_after_bar_timestamp, str):
        raise TypeError('activation_after_bar_timestamp must be a timezone-aware ISO timestamp')
    try:
        activation_dt = datetime.fromisoformat(
            activation_after_bar_timestamp.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError('activation_after_bar_timestamp must be a valid ISO timestamp') from exc
    if activation_dt.tzinfo is None or activation_dt.utcoffset() is None:
        raise ValueError('activation_after_bar_timestamp must be timezone-aware')
    activation_after_bar_timestamp = activation_dt.astimezone(timezone.utc).isoformat()

    known_ids = set(strategy_ids)
    if not known_ids or any(not isinstance(item, str) or not item for item in known_ids):
        raise ValueError('strategy_ids must contain non-empty identifiers')
    rows = list(selections)
    if any(not isinstance(row, Mapping) for row in rows):
        raise TypeError('every selection must be a mapping')

    selection_by_regime = {}
    diagnostics = {}
    for regime in sorted(SELECTABLE_REGIMES):
        observed = [row for row in rows if row.get('market_regime') == regime]
        counts = {}
        for row in observed:
            strategy_id = row.get('oos_strategy_id')
            approved_status = row.get('selection_status') in _APPROVED_SELECTION_STATUSES
            if cost_mode == 'disabled':
                approved_status = approved_status or row.get('selection_status') == 'RESEARCH_SELECTED_COSTS_DISABLED'
            if (strategy_id in known_ids and approved_status
                    and (row.get('costs_complete') is True
                         or (cost_mode == 'disabled'
                             and row.get('selection_status') == 'RESEARCH_SELECTED_COSTS_DISABLED'))):
                counts[strategy_id] = counts.get(strategy_id, 0) + 1
        winner = max(counts, key=counts.get) if counts else None
        winner_count = counts.get(winner, 0) if winner else 0
        observed_count = len(observed)
        winner_ratio = winner_count / observed_count if observed_count else 0.0
        accepted = observed_count >= min_folds and winner is not None and winner_ratio >= ratio
        selection_by_regime[regime] = winner if accepted else None
        diagnostics[regime] = {
            'observed_folds': observed_count,
            'approved_strategy_counts': counts,
            'selected_strategy_id': winner if accepted else None,
            'selection_ratio': winner_ratio,
            'required_selection_ratio': ratio,
            'min_folds': min_folds,
            'reason': ('stable_prior_oos_selection' if accepted else
                       'insufficient_regime_folds' if observed_count < min_folds else
                       'no_stable_cost_complete_selection'),
        }
    manifest = {
        'schema_version': 1,
        'cost_mode': cost_mode,
        'selection_by_regime': selection_by_regime,
        'diagnostics': diagnostics,
        'source_fold_count': len(rows),
        'strategy_ids': sorted(known_ids),
        'activation_after_bar_timestamp': activation_after_bar_timestamp,
        'deployment_eligible': False,
        'execution_enabled': False,
    }
    manifest['manifest_sha256'] = _canonical_hash(manifest)
    return manifest


class ShadowLedger:
    """Append-only JSONL ledger with process locking and event-id deduplication."""

    def __init__(self, path):
        self.path = Path(path)

    def _read_existing(self):
        if not self.path.exists():
            return []
        rows = []
        with self.path.open('r', encoding='utf-8') as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f'corrupt shadow ledger at line {line_number}') from exc
                if not isinstance(row, dict) or not isinstance(row.get('event_id'), str):
                    raise ValueError(f'corrupt shadow ledger event at line {line_number}')
                if row.get('execution_enabled') is not False:
                    raise ValueError(f'unsafe shadow ledger event at line {line_number}')
                rows.append(row)
        return rows

    def append_events(self, events):
        events = list(events)
        for event in events:
            if not isinstance(event, dict) or not event.get('event_id'):
                raise ValueError('every shadow event must have an event_id')
            if event.get('execution_enabled') is not False:
                raise ValueError('shadow ledger refuses events with execution enabled')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)
        appended = 0
        with self.path.open('a+', encoding='utf-8') as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            existing = self._read_existing()
            existing_by_id = {row['event_id']: row for row in existing}
            known = set(existing_by_id)
            for event in events:
                safe_event = _json_safe(event)
                event_id = safe_event['event_id']
                if event_id in known:
                    if existing_by_id.get(event_id) != safe_event:
                        raise ValueError('conflicting shadow event id; refusing to mutate append-only history')
                    continue
                stream.write(json.dumps(safe_event, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n')
                known.add(event_id)
                existing_by_id[event_id] = safe_event
                appended += 1
            stream.flush()
            os.fsync(stream.fileno())
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        return appended, len(known)

    def validate_cycle_identity(self, instrument, timeframe, bars, timestamps_by_index,
                                selector_sha256, execution_sha256,
                                regime_classifier_sha256, strategy_versions):
        previous = [
            row for row in self._read_existing()
            if row.get('event_type') == 'SHADOW_CYCLE'
            and row.get('instrument') == instrument
            and row.get('timeframe') == timeframe
        ]
        if not previous:
            return
        previous.sort(key=lambda row: row.get('as_of', ''))
        latest = previous[-1]
        if latest.get('selector_sha256') != selector_sha256:
            raise ValueError('shadow selector changed; start a new ledger for a new frozen selection')
        if latest.get('execution_sha256') != execution_sha256:
            raise ValueError('shadow execution/cost assumptions changed; start a new ledger')
        if latest.get('regime_classifier_sha256') != regime_classifier_sha256:
            raise ValueError('shadow regime classifier changed; start a new ledger')
        if latest.get('strategy_versions') != strategy_versions:
            raise ValueError('shadow strategy version changed; start a new ledger for a new frozen version')
        previous_as_of = latest.get('as_of')
        matching_index = next(
            (index for index, timestamp in timestamps_by_index.items()
             if timestamp == previous_as_of), None,
        )
        if matching_index is None:
            raise ValueError('shadow history no longer contains the previous checkpoint')
        prefix_hash = _canonical_hash([
            {key: bar[key] for key in sorted(bar)} for bar in bars[:matching_index + 1]
        ])
        if prefix_hash != latest.get('data_sha256'):
            raise ValueError('historical BID/ASK prefix changed; refusing to rewrite shadow history')

    def read(self):
        return self._read_existing()


class _RegimeRoutedStrategy:
    def __init__(self, strategy, regimes_by_index, index_by_timestamp, selection_by_regime,
                 captured_signals, first_eligible_index=0):
        self.strategy = strategy
        self.strategy_id = strategy.strategy_id
        self.regimes_by_index = regimes_by_index
        self.index_by_timestamp = index_by_timestamp
        self.selection_by_regime = selection_by_regime
        self.captured_signals = captured_signals
        self.first_eligible_index = first_eligible_index

    def __getattr__(self, name):
        return getattr(self.strategy, name)

    def generate_signal(self, snapshot, context):
        timestamp = _utc_iso(snapshot.timestamp)
        index = self.index_by_timestamp[timestamp]
        regime = self.regimes_by_index[index]
        if index < self.first_eligible_index:
            return None
        if self.selection_by_regime.get(regime) != self.strategy_id:
            return None
        signal = self.strategy.generate_signal(snapshot, context)
        if signal is not None:
            if not isinstance(signal, StrategySignal):
                raise TypeError(f'{self.strategy_id} must return StrategySignal or None')
            if signal.strategy_id != self.strategy_id or signal.instrument != snapshot.instrument:
                raise ValueError('signal strategy_id/instrument does not match its Shadow strategy')
            if _utc_iso(signal.timestamp) != timestamp:
                raise ValueError('signal timestamp must equal the snapshot decision timestamp')
            self.captured_signals.append({
                'index': index, 'regime': regime, 'signal': signal,
            })
        return signal

    def manage_position(self, position, snapshot, context):
        return self.strategy.manage_position(position, snapshot, context)


def _event(event_type, identity_parts, **fields):
    return {
        'schema_version': 1,
        'event_id': _canonical_hash([event_type, *identity_parts]),
        'event_type': event_type,
        'execution_enabled': False,
        **fields,
    }


def run_shadow_cycle(
    quote_bars, instrument, strategies, snapshot_factory, cost_profile,
    selection_by_regime, ledger_path, *, cycle_id=None, strategy_versions=None,
    context=None, execution_options=None, hysteresis_confirm_bars=2,
):
    """Replay one instrument's closed bars and append hypothetical shadow events.

    Strategy positions are maintained in independent shadow books. New entries
    are gated by the frozen regime map; open positions continue to be managed
    by their originating strategy. No broker or notification API is called.
    """
    strategies = list(strategies)
    if not quote_bars:
        raise ValueError('quote_bars cannot be empty')
    if not isinstance(instrument, str) or not instrument.strip():
        raise ValueError('instrument is required')
    if not isinstance(selection_by_regime, Mapping):
        raise TypeError('selection_by_regime must be a mapping')
    if 'selection_by_regime' not in selection_by_regime or 'manifest_sha256' not in selection_by_regime:
        raise ValueError('shadow mode requires a frozen selection manifest from freeze_shadow_selection')
    manifest_payload = dict(selection_by_regime)
    manifest_sha256 = manifest_payload.pop('manifest_sha256')
    if _canonical_hash(manifest_payload) != manifest_sha256:
        raise ValueError('frozen selection manifest hash mismatch')
    if selection_by_regime.get('deployment_eligible') is not False or selection_by_regime.get('execution_enabled') is not False:
        raise ValueError('selection manifest must be research-only and execution-disabled')
    activation_value = selection_by_regime.get('activation_after_bar_timestamp')
    if not isinstance(activation_value, str):
        raise ValueError('frozen selection manifest requires activation_after_bar_timestamp')
    try:
        activation_dt = datetime.fromisoformat(activation_value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError('invalid frozen activation timestamp') from exc
    if activation_dt.tzinfo is None or activation_dt.utcoffset() is None:
        raise ValueError('frozen activation timestamp must be timezone-aware')
    activation_epoch = activation_dt.timestamp()
    first_eligible_index = next(
        (index for index, bar in enumerate(quote_bars)
         if float(bar['timestamp']) > activation_epoch),
        len(quote_bars),
    )
    if selection_by_regime.get('cost_mode') != 'disabled':
        raise ValueError('shadow mode requires a cost-disabled research selection manifest')
    selection_map = dict(selection_by_regime['selection_by_regime'])
    if set(selection_map) - set(SELECTABLE_REGIMES):
        raise ValueError('selection map contains unsupported regimes')
    ids = [getattr(strategy, 'strategy_id', None) for strategy in strategies]
    if not ids or any(not isinstance(value, str) or not value for value in ids):
        raise ValueError('strategies must define strategy_id')
    if len(set(ids)) != len(ids):
        raise ValueError('strategy_id values must be unique')
    if set(selection_by_regime.get('strategy_ids', [])) != set(ids):
        raise ValueError('frozen selection manifest strategy_ids do not match supplied strategy set')
    if any(value is not None and value not in ids for value in selection_map.values()):
        raise ValueError('selection map references a strategy not supplied to the shadow runner')
    if not callable(snapshot_factory):
        raise TypeError('snapshot_factory must be callable')
    if not isinstance(cost_profile, dict):
        raise TypeError('cost_profile must be a dict')
    shadow_execution_options = dict(execution_options or {})
    if shadow_execution_options.get('close_at_end_of_data', False) is not False:
        raise ValueError('shadow mode must preserve open positions; close_at_end_of_data cannot be enabled')
    shadow_execution_options['close_at_end_of_data'] = False
    shadow_execution_options['cost_mode'] = 'disabled'
    shadow_execution_options['slippage_bps_per_side'] = 0.0
    neutral_cost_profile = {
        'commission_bps_per_side': 0.0,
        'financing_daily_pct': {'long': 0.0, 'short': 0.0},
        'spread_is_broker_actual': False,
        'spread_source': 'disabled; midpoint execution',
        'financing_source': 'disabled',
        'quote_source': 'midpoint cost-neutral research mode',
    }

    context = context or StrategyContext()
    if not isinstance(context, StrategyContext):
        raise TypeError('context must be StrategyContext')
    versions = dict(strategy_versions or {})
    strategy_version_map = {}
    for strategy in strategies:
        try:
            implementation = inspect.getsource(strategy.__class__)
        except (OSError, TypeError):
            implementation = f'{strategy.__class__.__module__}.{strategy.__class__.__qualname__}'
        config = {
            'class': f'{strategy.__class__.__module__}.{strategy.__class__.__qualname__}',
            'implementation_sha256': hashlib.sha256(implementation.encode('utf-8')).hexdigest(),
            'parameters': vars(strategy),
        }
        strategy_version_map[strategy.strategy_id] = versions.get(
            strategy.strategy_id, _canonical_hash(config)[:16])
    if any(not isinstance(value, str) or not value for value in strategy_version_map.values()):
        raise ValueError('strategy versions must be non-empty strings')

    tracker = RegimeHysteresis(confirm_bars=hysteresis_confirm_bars)
    regimes_by_index = {}
    index_by_timestamp = {}
    timestamps_by_index = {}
    for index in range(len(quote_bars)):
        snapshot = snapshot_factory(index)
        if not isinstance(snapshot, MarketSnapshot) or snapshot.instrument != instrument:
            raise ValueError('snapshot_factory must return a matching MarketSnapshot')
        timestamp = _utc_iso(snapshot.timestamp)
        if timestamp in index_by_timestamp:
            raise ValueError('snapshot timestamps must be unique')
        index_by_timestamp[timestamp] = index
        timestamps_by_index[index] = timestamp
        regimes_by_index[index] = tracker.update(instrument, classify_market_regime(snapshot))

    captured_signals = []
    routed = [
        _RegimeRoutedStrategy(strategy, regimes_by_index, index_by_timestamp,
                              selection_map, captured_signals, first_eligible_index)
        for strategy in strategies
    ]
    execution_bars = midpoint_execution_bars(quote_bars)
    strategy_by_id = {strategy.strategy_id: strategy for strategy in strategies}
    backtest = {'strategies': {}, 'cost_mode': 'disabled', 'costs_applied': False}
    for strategy in strategies:
        backtest['strategies'][strategy.strategy_id] = {
            'trades': [], 'open_positions': [], 'candidate_signal_count': 0,
            'candidate_trade_count': 0, 'costs_complete': False,
        }
    # Generate every eligible signal first. Each signal is then simulated in
    # isolation so a candidate later blocked by the shared Risk Layer cannot
    # consume a strategy's simulated position slot or suppress later signals.
    for index in range(max(0, len(quote_bars) - 1)):
        snapshot = snapshot_factory(index)
        for routed_strategy in routed:
            routed_strategy.generate_signal(snapshot, context)

    simulation_options = dict(shadow_execution_options)
    simulation_options.pop('apply_strategy_daily_limit', None)
    simulation_options['daily_loss_limit_r'] = None
    simulation_options['max_trades_per_day'] = None
    simulation_options['close_at_end_of_data'] = False
    for captured in captured_signals:
        signal = captured['signal']
        strategy = strategy_by_id[signal.strategy_id]
        plan = signal.position_plan
        direction = signal.direction.value if hasattr(signal.direction, 'value') else str(signal.direction)
        signal_snapshot = snapshot_factory(captured['index'])
        signal_map = {
            'direction': direction,
            'stop_loss': plan.stop_loss,
            'take_profit': plan.take_profit,
            'max_holding_bars': plan.max_holding_bars,
            'confidence': signal.confidence,
            'strategy_id': signal.strategy_id,
            'partial_take_profit': signal.metadata.get('partial_take_profit'),
            'partial_fraction': signal.metadata.get('partial_fraction', 0.5),
            'move_stop_to_entry_after_partial': signal.metadata.get('move_stop_to_entry_after_partial', False),
            'atr': signal.metadata.get('atr', signal_snapshot.indicators.get('atr', 0.0)),
        }

        def position_manager(position, bar_index, bar, _strategy=strategy):
            entry_bar = execution_bars[position['entry_index']]
            state = PositionState(
                instrument=instrument,
                strategy_id=_strategy.strategy_id,
                direction=Direction(position['direction']),
                entry=position['entry_price'],
                stop_loss=position['stop_loss'],
                take_profit=position['take_profit'],
                opened_at=datetime.fromtimestamp(float(entry_bar['timestamp']), timezone.utc),
                bars_held=bar_index - position['entry_index'] + 1,
                metadata={'signal_index': position['signal_index']},
            )
            decision = _strategy.manage_position(state, snapshot_factory(bar_index), context)
            return decision

        simulated = simulate_portfolio(
            execution_bars, {captured['index']: signal_map}, neutral_cost_profile,
            position_manager=position_manager, **simulation_options,
        )
        bucket = backtest['strategies'][strategy.strategy_id]
        bucket['candidate_signal_count'] += 1
        for trade in simulated.get('trades', []):
            bucket['trades'].append(dict(trade, strategy_id=strategy.strategy_id))
        if simulated.get('open_position'):
            bucket['open_positions'].append(dict(
                simulated['open_position'], strategy_id=strategy.strategy_id))
    for bucket in backtest['strategies'].values():
        bucket['candidate_trade_count'] = len(bucket['trades'])

    as_of = _utc_iso(snapshot_factory(len(quote_bars) - 1).timestamp)
    timeframe = snapshot_factory(len(quote_bars) - 1).timeframe
    selector_hash = manifest_sha256
    data_hash = _canonical_hash([
        {key: bar[key] for key in sorted(bar)} for bar in quote_bars
    ])
    execution_hash = _canonical_hash({
        'cost_mode': 'disabled',
        'cost_profile': neutral_cost_profile,
        'execution_options': shadow_execution_options,
        'risk_layer_config': {'risk_per_trade_pct': 1.0, 'max_daily_loss_pct': 3.0,
                              'max_concurrent_positions': 2, 'max_open_risk_pct': 2.0,
                              'max_trades_per_day': 3,
                              'strategy_max_trades_per_day': {
                                  strategy.strategy_id: int(strategy.max_daily_trades)
                                  for strategy in strategies if hasattr(strategy, 'max_daily_trades')},
                              'session_timezone': shadow_execution_options.get('session_timezone', 'Europe/Warsaw')},
        'risk_layer_source_sha256': hashlib.sha256(inspect.getsource(apply_simulated_risk_layer).encode('utf-8')).hexdigest(),
        'hysteresis_confirm_bars': hysteresis_confirm_bars,
        'context': {'parameters': dict(context.parameters),
                    'account_equity': context.account_equity,
                    'risk_fraction': context.risk_fraction},
    })
    regime_classifier_hash = hashlib.sha256((
        inspect.getsource(classify_market_regime)
        + inspect.getsource(RegimeHysteresis)
        + inspect.getsource(RegimeThresholds)
    ).encode('utf-8')).hexdigest()
    ledger = ShadowLedger(ledger_path)
    ledger.validate_cycle_identity(
        instrument, timeframe, quote_bars, timestamps_by_index,
        selector_hash, execution_hash, regime_classifier_hash,
        strategy_version_map,
    )
    cycle_id = cycle_id or _canonical_hash([
        instrument, timeframe, as_of, selector_hash, data_hash,
    ])[:24]
    identity_fields = {
        'instrument': instrument, 'timeframe': timeframe,
        'selector_sha256': selector_hash, 'execution_sha256': execution_hash,
        'regime_classifier_sha256': regime_classifier_hash,
        'deployment_eligible': False,
    }
    cycle_fields = {
        **identity_fields, 'cycle_id': cycle_id, 'as_of': as_of,
        'data_sha256': data_hash,
    }
    candidate_trades = []
    candidate_open_positions = []
    for strategy_id, result in backtest['strategies'].items():
        candidate_trades.extend(dict(trade, strategy_id=strategy_id)
                                for trade in result.get('trades', []))
        candidate_open_positions.extend(
            dict(position, strategy_id=strategy_id)
            for position in result.get('open_positions', [])
        )
    strategy_daily_limits = {
        strategy.strategy_id: int(strategy.max_daily_trades)
        for strategy in strategies if hasattr(strategy, 'max_daily_trades')
    }
    risk_layer = apply_simulated_risk_layer(
        candidate_trades, execution_bars, open_positions=candidate_open_positions,
        strategy_max_trades_per_day=strategy_daily_limits,
        risk_per_trade_pct=1.0, max_daily_loss_pct=3.0,
        max_concurrent_positions=2, max_open_risk_pct=2.0,
        max_trades_per_day=3,
        session_timezone=shadow_execution_options.get('session_timezone', 'Europe/Warsaw'),
        bar_seconds=int(shadow_execution_options.get('bar_seconds', 3600)),
    )
    accepted_trade_keys = {
        (row['strategy_id'], int(row['signal_index']), int(row['entry_index']), int(row['exit_index']))
        for row in risk_layer['accepted_trades']
    }
    accepted_open_keys = {
        (row['strategy_id'], int(row['signal_index']), int(row['entry_index']))
        for row in risk_layer['accepted_open_positions']
    }
    blocked_trade_map = {
        (row['strategy_id'], int(row['signal_index']), int(row['entry_index']), int(row['exit_index'])): row
        for row in risk_layer['blocked_trades']
    }
    blocked_open_map = {
        (row['strategy_id'], int(row['signal_index']), int(row['entry_index'])): row
        for row in risk_layer['blocked_open_positions']
    }
    events = []
    latest_regime = regimes_by_index[len(quote_bars) - 1]
    events.append(_event(
        'MARKET_REGIME',
        [instrument, timeframe, as_of, selector_hash, regime_classifier_hash],
        **identity_fields, as_of=as_of, market_regime=latest_regime,
        selected_strategy_id=selection_map.get(latest_regime),
    ))

    signal_count = 0
    for captured in captured_signals:
        signal = captured['signal']
        signal_count += 1
        signal_time = _utc_iso(signal.timestamp)
        strategy_id = signal.strategy_id
        events.append(_event(
            'SHADOW_SIGNAL',
            [instrument, timeframe, strategy_id, strategy_version_map[strategy_id],
             selector_hash, regime_classifier_hash, signal_time, signal.direction.value],
            **identity_fields, strategy_id=strategy_id,
            strategy_version=strategy_version_map[strategy_id],
            market_regime=captured['regime'], signal_timestamp=signal_time,
            direction=signal.direction.value, confidence=signal.confidence,
            reference_entry=signal.entry,
            stop_loss=signal.position_plan.stop_loss,
            take_profit=signal.position_plan.take_profit,
            metadata=dict(signal.metadata),
        ))

    closed_trades = []
    open_positions = []
    for strategy_id, result in backtest['strategies'].items():
        version = strategy_version_map[strategy_id]
        for trade in result.get('trades', []):
            key = (strategy_id, int(trade['signal_index']),
                   int(trade['entry_index']), int(trade['exit_index']))
            if key not in accepted_trade_keys:
                continue
            signal_index = int(trade['signal_index'])
            entry_index = int(trade['entry_index'])
            exit_index = int(trade['exit_index'])
            trade_regime = regimes_by_index[signal_index]
            trade_row = dict(trade)
            trade_row['market_regime'] = trade_regime
            trade_row['risk_layer_status'] = 'ACCEPTED'
            closed_trades.append(trade_row)
            signal_time = _utc_iso(snapshot_factory(signal_index).timestamp)
            close_offset = datetime.fromisoformat(as_of).astimezone(timezone.utc).timestamp() - float(quote_bars[-1]['timestamp'])
            entry_time = _utc_iso(float(quote_bars[entry_index]['timestamp']))
            exit_time = _utc_iso(float(quote_bars[exit_index]['timestamp']) + close_offset)
            events.append(_event(
                'SHADOW_TRADE_CLOSED',
                [instrument, timeframe, strategy_id, version, selector_hash, regime_classifier_hash, signal_time, entry_time, exit_time],
                **identity_fields, strategy_id=strategy_id, strategy_version=version,
                market_regime=trade_regime, signal_timestamp=signal_time,
                entry_timestamp=entry_time, exit_timestamp=exit_time,
                direction=trade['direction'], entry_price=trade['entry_price'],
                exit_price=trade['exit_price'], exit_reason=trade['exit_reason'],
                gross_r=trade.get('gross_r', trade['net_r']), net_r=trade['net_r'],
                risk_layer_account_pnl=next(
                    row['risk_layer_account_pnl'] for row in risk_layer['accepted_trades']
                    if (row['strategy_id'], int(row['signal_index']), int(row['entry_index']),
                        int(row['exit_index'])) == key),
                commission_cost=0.0, financing_cost=0.0,
                slippage_bps_per_side=0.0, costs_complete=False, cost_mode='disabled',
                rollover_count=0, risk_layer_status='ACCEPTED',
            ))
        for open_position in result.get('open_positions', []):
            key = (strategy_id, int(open_position['signal_index']), int(open_position['entry_index']))
            if key not in accepted_open_keys:
                continue
            open_positions.append({
                'strategy_id': strategy_id, 'strategy_version': version,
                'market_regime_at_signal': regimes_by_index[int(open_position['signal_index'])],
                **open_position,
            })
            events.append(_event(
                'SHADOW_POSITION_SNAPSHOT',
                [instrument, timeframe, strategy_id, version, selector_hash, regime_classifier_hash, as_of,
                 int(open_position['signal_index'])],
                **identity_fields, as_of=as_of, strategy_id=strategy_id, strategy_version=version,
                market_regime=regimes_by_index[int(open_position['signal_index'])],
                direction=open_position['direction'],
                entry_price=open_position['entry_price'],
                stop_loss=open_position['stop_loss'],
                take_profit=open_position['take_profit'],
                signal_index=open_position['signal_index'],
                entry_index=open_position['entry_index'],
                bars_held=len(quote_bars) - 1 - int(open_position['entry_index']) + 1,
                partial_exits=open_position.get('partial_exits', []),
                risk_layer_status='ACCEPTED',
            ))
    for blocked in risk_layer['blocked_trades']:
        events.append(_event(
            'RISK_LAYER_BLOCK',
            [instrument, timeframe, blocked['strategy_id'], int(blocked['signal_index']),
             int(blocked['entry_index']), int(blocked['exit_index']), blocked['risk_block_reason']],
            **identity_fields, strategy_id=blocked['strategy_id'],
            signal_index=blocked['signal_index'], entry_index=blocked['entry_index'],
            exit_index=blocked['exit_index'], risk_block_reason=blocked['risk_block_reason'],
        ))
    for blocked in risk_layer['blocked_open_positions']:
        events.append(_event(
            'RISK_LAYER_BLOCK',
            [instrument, timeframe, blocked['strategy_id'], int(blocked['signal_index']),
             int(blocked['entry_index']), 'open', blocked['risk_block_reason']],
            **identity_fields, strategy_id=blocked['strategy_id'],
            signal_index=blocked['signal_index'], entry_index=blocked['entry_index'],
            risk_block_reason=blocked['risk_block_reason'], open_position=True,
        ))

    cycle_event = _event(
        'SHADOW_CYCLE',
        [instrument, timeframe, cycle_id, selector_hash, execution_hash, regime_classifier_hash, data_hash],
        **cycle_fields, selection_by_regime=selection_map,
        strategy_versions=strategy_version_map,
        signal_count=signal_count, closed_trade_count=len(closed_trades),
        open_position_count=len(open_positions),
        risk_layer_blocked_count=len(risk_layer['blocked_trades']) + len(risk_layer['blocked_open_positions']),
        risk_layer_summary={key: risk_layer[key] for key in (
            'risk_per_trade_pct', 'max_daily_loss_pct', 'max_concurrent_positions',
            'max_open_risk_pct', 'max_trades_per_day', 'strategy_max_trades_per_day',
            'kill_switch_days',
            'max_observed_open_risk_pct', 'max_observed_concurrent_positions',
            'open_risk_pct', 'open_position_count', 'equity_end',
        )},
        cost_mode='disabled', costs_applied=False,
        costs_complete=all(result['costs_complete']
                            for result in backtest['strategies'].values()),
    )
    events.append(cycle_event)
    appended, total = ledger.append_events(events)
    return {
        'mode': 'STRATEGY_SHADOW',
        'instrument': instrument, 'timeframe': timeframe, 'as_of': as_of,
        'cycle_id': cycle_id, 'latest_regime': latest_regime,
        'execution_sha256': execution_hash,
        'regime_classifier_sha256': regime_classifier_hash,
        'selection_by_regime': selection_map,
        'signal_count': signal_count, 'trade_count': len(closed_trades),
        'risk_layer': risk_layer, 'cost_mode': 'disabled', 'costs_applied': False,
        'open_position_count': len(open_positions),
        'open_positions': open_positions, 'closed_trades': closed_trades,
        'events_appended': appended, 'ledger_event_count': total,
        'ledger_path': str(ledger.path),
        'costs_complete': all(result['costs_complete']
                              for result in backtest['strategies'].values()),
        'execution_enabled': False, 'notifications_enabled': False,
        'broker_calls': 0, 'deployment_eligible': False,
        'backtest': backtest,
    }
