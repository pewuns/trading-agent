"""Runtime-injected signal manager; business behavior is kept compatible with agent.py."""

import json
import os
import uuid
from datetime import datetime

import pytz


class SignalManager:
    """Coordinates signal persistence, lifecycle evaluation and learning updates."""

    def __init__(self, file_path, archive_path, runtime):
        self.runtime = runtime
        self.file_path = file_path
        self.archive_path = archive_path
        self.signals = self.load_signals()

    def load_signals(self):
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                    if content.strip():
                        stored = json.loads(content)
                        from signals.persistence import normalize_stored_signals
                        return normalize_stored_signals(stored)
        except Exception as e:
            self.runtime.logger.warning(f"Nie udało się wczytać {self.file_path}: {e}")
        return {}

    def save_signals(self):
        from signals.persistence import atomic_write_signals
        return atomic_write_signals(self.file_path, self.signals, self.runtime.logger)

    def _append_archive(self, event, signal):
        from signals.persistence import build_archive_record
        from signals.archive import append_archive_record
        record = build_archive_record(
            event, signal, datetime.now(pytz.utc).isoformat()
        )
        return append_archive_record(self.archive_path, record, self.runtime.logger)

    def should_send_signal(self, signal, now=None):
        """Only allow new signals when the market has no active or recent position."""
        from signals.eligibility import can_send_signal
        now = now or datetime.now(pytz.utc)
        return can_send_signal(
            self.signals, signal, self.runtime.SIGNAL_COOLDOWN_HOURS, now, self.runtime._as_utc_datetime
        )

    def store_signal(self, signal):
        signal = dict(signal)
        timestamp = datetime.now(pytz.utc).isoformat()
        signal_id = uuid.uuid4().hex
        signal['signal_id'] = signal_id
        signal['key'] = f"{signal['name']}_{signal['direction']}"
        signal['timestamp'] = timestamp
        signal['last_evaluated_at'] = timestamp
        signal['status'] = 'open'
        signal['risk_distance'] = abs(signal['entry'] - signal['stop_loss'])
        signal['mae_percent'] = 0.0  # najgorszy dotychczasowy ruch przeciwko pozycji (Maximum Adverse Excursion)
        signal['mfe_percent'] = 0.0  # najlepszy dotychczasowy ruch na korzyść (Maximum Favorable Excursion)
        signal['bars_held'] = 0
        self.signals[signal_id] = signal
        if not self.save_signals():
            self.signals.pop(signal_id, None)
            return False
        if not self._append_archive('opened', signal):
            self.signals.pop(signal_id, None)
            self.save_signals()
            return False
        feature_store_file = (
            self.runtime.SHADOW_FEATURE_STORE_FILE if self.runtime.AGENT_MODE == self.runtime.RunMode.SHADOW else self.runtime.FEATURE_STORE_FILE
        )
        ledger_path = self.runtime.SHADOW_LEARNING_EVENTS_FILE if self.runtime.AGENT_MODE == self.runtime.RunMode.SHADOW else self.runtime.LEARNING_EVENTS_FILE
        from signals.creation import record_signal_creation
        record_signal_creation(
            signal,
            ledger=self.runtime.learning_ledger_factory(ledger_path),
            append_features=self.runtime.append_feature_store,
            feature_store_file=feature_store_file,
            log_signal=self.runtime.log_signal_per_mode,
        )
        return True

    def evaluate_open_signals(self, tf_weights, feature_weights=None, adaptive_threshold=None,
                               performance_stats=None, circuit_breaker=None,
                               max_age_hours=None, now=None):
        """Evaluate every available candle since the prior check; stop wins ties."""
        now = now or datetime.now(pytz.utc)
        if max_age_hours is None:
            max_age_hours = self.runtime.signal_timeout_hours
        data_by_name = {}
        any_update = False
        for signal_id, sig in list(self.signals.items()):
            if sig.get('status') != 'open':
                continue
            try:
                signal_time = self.runtime._as_utc_datetime(sig['timestamp'])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            age_hours = (now - signal_time).total_seconds() / 3600
            name = sig.get('name')
            market_info = self.runtime.MARKETS.get(name)
            if not market_info:
                continue
            if name not in data_by_name:
                data_by_name[name] = self.runtime.get_price_data(name, market_info['symbol'], '15m', '5d')
            data, _src = data_by_name[name]
            if not data or not data.get('prices'):
                continue

            direction = sig['direction']
            entry = sig['entry']
            last_evaluated = self.runtime._as_utc_datetime(
                sig.get('last_evaluated_at') or sig['timestamp']
            )
            from signals.evaluation import completed_bars_since_signal
            bars_since_signal, current_price = completed_bars_since_signal(
                self.runtime._ohlcv_bars(data), signal_time, now
            )
            # Resolve the opening strategy once per position cycle. Legacy
            # signals without an ID inherit the current assignment; known IDs
            # are always resolved by their recorded version.
            strategy_id = sig.get('strategy_id')
            strategy = None
            try:
                registry = self.runtime.STRATEGY_REGISTRY
                if not strategy_id:
                    strategy_id = registry.strategy_id_for(name)
                    sig['strategy_id'] = strategy_id
                strategy = registry.resolve_by_id(name, strategy_id)
                if sig.get('strategy_number') is None:
                    sig['strategy_number'] = getattr(strategy, 'strategy_number', None)
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                self.runtime.logger.warning(
                    f"Nie można rozwiązać strategii {strategy_id!r} dla {name}: {error}"
                )

            outcome = None
            exit_price = None
            exit_bar_timestamp = None
            exit_at = None

            bars_held = int(sig.get(
                'bars_held',
                sum(1 for _, close_time in bars_since_signal if close_time <= last_evaluated),
            ))
            for bar, bar_close_time in bars_since_signal:
                if bar_close_time <= last_evaluated:
                    continue
                from signals.lifecycle import evaluate_bar
                bar_result = evaluate_bar(sig, bar)
                sig['mae_percent'] = min(
                    sig.get('mae_percent', 0.0), bar_result['adverse_move']
                )
                sig['mfe_percent'] = max(
                    sig.get('mfe_percent', 0.0), bar_result['favorable_move']
                )
                sig['last_evaluated_at'] = bar_close_time.isoformat()
                last_evaluated = bar_close_time
                any_update = True

                strategy_decision_event = None
                if bar_result['outcome'] is not None:
                    # The execution guard remains authoritative: SL wins ties,
                    # and gap fills continue to use the established OHLC rules.
                    outcome = bar_result['outcome']
                    sig['exit_reason'] = bar_result['exit_reason']
                    exit_price = bar_result['exit_price']
                    exit_bar_timestamp = bar['timestamp'].isoformat()
                    exit_at = bar_close_time
                else:
                    # A signal is managed by the exact strategy version that
                    # opened it, not by whatever strategy may now be assigned.
                    if strategy is not None:
                        from strategies.interface import (
                            Direction, ExitAction, MarketSnapshot,
                            PositionState, StrategyContext,
                        )
                        position = PositionState(
                            instrument=name,
                            strategy_id=strategy_id,
                            direction=Direction(direction),
                            entry=float(entry),
                            stop_loss=float(sig['stop_loss']),
                            take_profit=float(sig['take_profit']),
                            opened_at=signal_time,
                            bars_held=bars_held,
                            metadata=sig.get('strategy_metadata') or {},
                        )
                        snapshot = MarketSnapshot(
                            instrument=name,
                            timestamp=bar_close_time,
                            timeframe=sig.get('timeframe', '15m'),
                            price=float(bar['close']),
                            indicators={
                                'open': float(bar['open']),
                                'high': float(bar['high']),
                                'low': float(bar['low']),
                                'close': float(bar['close']),
                            },
                            context={'signal_metadata': sig.get('strategy_metadata') or {}},
                        )
                        context = StrategyContext(
                            parameters=sig.get('strategy_parameters') or {},
                            risk_fraction=float(sig.get('risk_fraction') or 0.01),
                        )
                        decision = strategy.manage_position(position, snapshot, context)
                        strategy_decision_event = {
                            'action': decision.action,
                            'reason': decision.reason,
                            'reference_price': decision.reference_price,
                            'metadata': decision.metadata,
                        }
                        if decision.action == ExitAction.CLOSE:
                            exit_price = (
                                decision.reference_price
                                if decision.reference_price is not None
                                else float(bar['close'])
                            )
                            directional_move = (
                                exit_price - entry if direction == 'LONG'
                                else entry - exit_price
                            )
                            outcome = 'win' if directional_move > 0 else 'loss'
                            sig['exit_reason'] = decision.reason
                            sig['strategy_exit_metadata'] = dict(decision.metadata)
                            exit_bar_timestamp = bar['timestamp'].isoformat()
                            exit_at = bar_close_time

                try:
                    from signals.strategy_telemetry import (
                        append_strategy_event, build_position_bar_event,
                    )
                    bar_event = build_position_bar_event(
                        signal=sig,
                        bar=bar,
                        bar_close_time=bar_close_time,
                        bracket_result=bar_result,
                        strategy_decision=strategy_decision_event,
                        bars_held=bars_held + 1,
                        mae_percent=sig.get('mae_percent', 0.0),
                        mfe_percent=sig.get('mfe_percent', 0.0),
                    )
                    append_strategy_event(
                        self.runtime.strategy_telemetry_file, bar_event, self.runtime.logger
                    )
                except Exception as telemetry_error:
                    self.runtime.logger.warning(
                        f"Nie udało się zapisać telemetry świecy {name}: {telemetry_error}"
                    )
                bars_held += 1
                sig['bars_held'] = bars_held
                if outcome is not None:
                    break

            if outcome is None:
                from signals.outcomes import evaluate_forced_exit
                forced_exit = evaluate_forced_exit(
                    sig, current_price, age_hours, max_age_hours,
                    self.runtime.should_force_session_exit(market_info, now),
                    bars_since_signal[-1][1] if bars_since_signal else now,
                    now,
                )
                if forced_exit is not None:
                    sig['mae_percent'] = forced_exit['mae_percent']
                    sig['mfe_percent'] = forced_exit['mfe_percent']
                    outcome = forced_exit['outcome']
                    exit_price = forced_exit['exit_price']
                    exit_at = forced_exit['exit_at']
                    sig['exit_reason'] = forced_exit['exit_reason']
                    any_update = True

            if outcome is None:
                continue

            risk_distance = sig.get('risk_distance') or abs(entry - sig['stop_loss'])
            from signals.outcomes import calculate_trade_result
            trade_result = calculate_trade_result(
                direction, entry, exit_price, risk_distance,
                sig.get('spread_abs_estimate', 0.0), sig.get('costs_verified', False),
            )
            sig['status'] = 'closed'
            sig['outcome'] = outcome
            sig['closed_price'] = exit_price
            sig['closed_at'] = exit_at.isoformat()
            if exit_bar_timestamp:
                sig['exit_bar_timestamp'] = exit_bar_timestamp
            sig.update(trade_result)
            try:
                from signals.strategy_telemetry import (
                    append_strategy_event, build_position_closed_event,
                )
                close_source = (
                    'forced' if sig.get('exit_reason') in ('session_end', 'max_age')
                    else 'strategy' if sig.get('strategy_exit_metadata') is not None
                    else 'bracket'
                )
                closed_event = build_position_closed_event(
                    signal=sig,
                    outcome=outcome,
                    exit_price=exit_price,
                    exit_at=exit_at,
                    trade_result=trade_result,
                    close_source=close_source,
                )
                append_strategy_event(
                    self.runtime.strategy_telemetry_file, closed_event, self.runtime.logger
                )
            except Exception as telemetry_error:
                self.runtime.logger.warning(
                    f"Nie udało się zapisać telemetry zamknięcia {name}: {telemetry_error}"
                )

            ledger_path = self.runtime.SHADOW_LEARNING_EVENTS_FILE if self.runtime.AGENT_MODE == self.runtime.RunMode.SHADOW else self.runtime.LEARNING_EVENTS_FILE
            ledger = self.runtime.learning_ledger_factory(ledger_path)
            from signals.learning_updates import apply_learning_updates
            apply_learning_updates(
                ledger=ledger,
                signal_id=signal_id,
                signal=sig,
                market=name,
                direction=direction,
                outcome=outcome,
                exit_price=exit_price,
                timeframe_weights=tf_weights,
                feature_weights=feature_weights,
                adaptive_threshold=adaptive_threshold,
                performance_stats=performance_stats,
                should_update_weights=self.runtime.should_update_weights,
                should_update_threshold=self.runtime.should_update_threshold,
                should_record_stats=self.runtime.should_record_stats,
            )

            from signals.circuit_breaker import record_closed_trade
            record_closed_trade(
                circuit_breaker=circuit_breaker,
                outcome=outcome,
                exit_reason=sig.get('exit_reason'),
                gross_r=sig['gross_r_multiple'],
                closed_at=sig['closed_at'],
                should_record_stats=self.runtime.should_record_stats,
            )

            from signals.reporting import report_closed_signal
            report_closed_signal(
                signal_id=signal_id,
                outcome=outcome,
                signal=sig,
                append_archive=self._append_archive,
                log_trade_outcome=self.runtime.log_trade_outcome,
                logger=self.runtime.logger,
            )

        if any_update:
            self.save_signals()
