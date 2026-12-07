"""Fair multi-strategy comparison on identical BID/ASK data and walk-forward folds.

This module is deliberately research-only. It never selects a live strategy,
updates model weights, persists trading state, or places orders.
"""

from __future__ import annotations

from datetime import datetime, timezone
from copy import deepcopy
from math import isfinite
from typing import Callable, Iterable

from backtest_engine import chronological_walk_forward_splits, simulate_portfolio, midpoint_execution_bars
from robustness_suite import (
    calculate_wfe, summarize_wfe, monte_carlo_stress, validate_timestamp_integrity, session_window_utc, plateau_test,
)
from post_backtest_critic import PostBacktestCritic
from market_regime_selector import (
    RegimeHysteresis, SELECTABLE_REGIMES, classify_market_regime,
)
from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionState,
    StrategyContext, StrategySignal,
)


def _validate_strategy_set(strategies: Iterable):
    strategies = list(strategies)
    if not strategies:
        raise ValueError('at least one strategy is required')
    ids = [getattr(strategy, 'strategy_id', None) for strategy in strategies]
    if any(not isinstance(value, str) or not value.strip() for value in ids):
        raise ValueError('every strategy must define a non-empty strategy_id')
    if len(set(ids)) != len(ids):
        raise ValueError('strategy_id values must be unique')
    for strategy in strategies:
        if not callable(getattr(strategy, 'generate_signal', None)):
            raise TypeError(f'{strategy.strategy_id} must implement generate_signal')
        if not callable(getattr(strategy, 'manage_position', None)):
            raise TypeError(f'{strategy.strategy_id} must implement manage_position')
    return strategies


def _as_utc_timestamp(value):
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('snapshot timestamps must be timezone-aware')
        return value.astimezone(timezone.utc)
    return datetime.fromtimestamp(float(value), timezone.utc)


def run_multi_strategy_backtest(
    quote_bars, instrument, strategies, snapshot_factory, cost_profile, *,
    context=None, start_index=0, stop_index=None, cooldown_bars=0,
    execution_options=None,
):
    """Run each strategy independently over the same bars, costs and execution rules.

    ``snapshot_factory(index)`` must return a point-in-time MarketSnapshot and
    must not expose data after that bar's close. Entries are executed by the
    shared portfolio simulator at the next bar's executable BID/ASK open.
    """
    strategies = _validate_strategy_set(strategies)
    if not isinstance(instrument, str) or not instrument.strip():
        raise ValueError('instrument is required')
    if not callable(snapshot_factory):
        raise TypeError('snapshot_factory must be callable')
    if not isinstance(cost_profile, dict):
        raise TypeError('cost_profile must be a dict')
    if not isinstance(quote_bars, (list, tuple)) or len(quote_bars) < 2:
        raise ValueError('at least two chronological BID/ASK bars are required')
    stop_index = len(quote_bars) if stop_index is None else int(stop_index)
    start_index = int(start_index)
    if start_index < 0 or stop_index > len(quote_bars) or start_index >= stop_index:
        raise ValueError('invalid start_index/stop_index range')
    if not isinstance(cooldown_bars, int) or cooldown_bars < 0:
        raise ValueError('cooldown_bars must be a non-negative integer')
    context = context or StrategyContext()
    if not isinstance(context, StrategyContext):
        raise TypeError('context must be StrategyContext')
    options = dict(execution_options or {})
    results = {}

    for strategy in strategies:
        signals = {}
        last_signal_index = -cooldown_bars - 1
        for index in range(start_index, min(stop_index - 1, len(quote_bars) - 1)):
            if index - last_signal_index < cooldown_bars:
                continue
            snapshot = snapshot_factory(index)
            if not isinstance(snapshot, MarketSnapshot):
                raise TypeError('snapshot_factory must return MarketSnapshot')
            if snapshot.instrument != instrument:
                raise ValueError('snapshot instrument does not match backtest instrument')
            signal = strategy.generate_signal(snapshot, context)
            if signal is None:
                continue
            if not isinstance(signal, StrategySignal):
                raise TypeError(f'{strategy.strategy_id} must return StrategySignal or None')
            if signal.strategy_id != strategy.strategy_id or signal.instrument != instrument:
                raise ValueError('signal strategy_id/instrument does not match its runner')
            if _as_utc_timestamp(signal.timestamp) != _as_utc_timestamp(snapshot.timestamp):
                raise ValueError('signal timestamp must equal the snapshot decision timestamp')
            direction = signal.direction.value if isinstance(signal.direction, Direction) else str(signal.direction)
            max_holding = signal.position_plan.max_holding_bars
            signals[index] = {
                'direction': direction,
                'stop_loss': signal.position_plan.stop_loss,
                'take_profit': signal.position_plan.take_profit,
                'max_holding_bars': max_holding,
                'confidence': signal.confidence,
                'strategy_id': signal.strategy_id,
                'partial_take_profit': signal.metadata.get('partial_take_profit'),
                'partial_fraction': signal.metadata.get('partial_fraction', 0.5),
                'move_stop_to_entry_after_partial': signal.metadata.get('move_stop_to_entry_after_partial', False),
                'atr': signal.metadata.get('atr', snapshot.indicators.get('atr', 0.0)),
            }
            last_signal_index = index

        def position_manager(position, index, bar, _strategy=strategy):
            entry_bar = quote_bars[position['entry_index']]
            opened_at = _as_utc_timestamp(entry_bar['timestamp'])
            state = PositionState(
                instrument=instrument,
                strategy_id=_strategy.strategy_id,
                direction=Direction(position['direction']),
                entry=position['entry_price'],
                stop_loss=position['stop_loss'],
                take_profit=position['take_profit'],
                opened_at=opened_at,
                bars_held=index - position['entry_index'] + 1,
                metadata={'signal_index': position['signal_index']},
            )
            snapshot = snapshot_factory(index)
            decision = _strategy.manage_position(state, snapshot, context)
            if not isinstance(decision, ExitDecision):
                raise TypeError(f'{_strategy.strategy_id}.manage_position must return ExitDecision')
            return decision

        strategy_execution_options = dict(options)
        if (hasattr(strategy, 'max_daily_trades')
                and strategy_execution_options.pop('apply_strategy_daily_limit', True)):
            strategy_execution_options['max_trades_per_day'] = int(strategy.max_daily_trades)
        else:
            strategy_execution_options.pop('apply_strategy_daily_limit', None)
        result = simulate_portfolio(
            quote_bars[:stop_index], signals, dict(cost_profile),
            position_manager=position_manager, **strategy_execution_options,
        )
        for trade in result.get('trades', []):
            trade['strategy_id'] = strategy.strategy_id
        if result.get('open_position') is not None:
            result['open_position']['strategy_id'] = strategy.strategy_id
        regime_trade_counts = {}
        for trade in result.get('trades', []):
            signal_index = int(trade['signal_index'])
            signal_snapshot = snapshot_factory(signal_index)
            regime = classify_market_regime(signal_snapshot)
            trade['market_regime'] = regime
            regime_trade_counts[regime] = regime_trade_counts.get(regime, 0) + 1
        result.update({
            'market_regime_trade_counts': regime_trade_counts,
            'strategy_id': strategy.strategy_id,
            'signal_count': len(signals),
            'evaluated_start_index': start_index,
            'evaluated_stop_index': stop_index,
            'instrument': instrument,
        })
        results[strategy.strategy_id] = result

    return {
        'instrument': instrument,
        'shared_data': {
            'bars_available': len(quote_bars),
            'bars_evaluated': stop_index - start_index,
            'start_index': start_index,
            'stop_index': stop_index,
            'quote_source': cost_profile.get('quote_source', 'historical BID/ASK'),
        },
        'cost_profile': dict(cost_profile),
        'strategies': results,
    }


def _summarize_strategy_folds(fold_results):
    trades = []
    fold_expectancies = []
    final_equities = []
    max_fold_dd = 0.0
    costs_complete = bool(fold_results)
    folds_with_trades = 0
    for fold_number, result in fold_results:
        values = [float(trade['net_r']) for trade in result['trades']]
        if values:
            folds_with_trades += 1
            fold_expectancies.append(sum(values) / len(values))
        trades.extend((fold_number, value) for value in values)
        final_equities.append(float(result['equity_end']))
        max_fold_dd = max(max_fold_dd, float(result['max_drawdown_r']))
        costs_complete = costs_complete and bool(result['costs_complete'])

    returns = [value for _, value in trades]
    mean_return = sum(returns) / len(returns) if returns else 0.0
    std_return = (sum((value - mean_return) ** 2 for value in returns) / (len(returns) - 1)) ** 0.5 if len(returns) > 1 else 0.0
    wins = sum(value > 0 for value in returns)
    losses = sum(value < 0 for value in returns)
    gross_wins = sum(value for value in returns if value > 0)
    gross_losses = -sum(value for value in returns if value < 0)
    # Each walk-forward OOS fold starts with reset equity. Recompute
    # drawdown from the trades included in this summary (which may already
    # be regime-filtered by the sequential selector), and reset the equity
    # peak at every fold boundary.
    max_dd = 0.0
    for _, result in fold_results:
        fold_cumulative = fold_peak = fold_drawdown = 0.0
        for trade in result.get('trades', []):
            fold_cumulative += float(trade['net_r'])
            fold_peak = max(fold_peak, fold_cumulative)
            fold_drawdown = max(fold_drawdown, fold_peak - fold_cumulative)
        max_dd = max(max_dd, fold_drawdown)
    fold_count = len(fold_results)
    fold_mean = sum(fold_expectancies) / len(fold_expectancies) if fold_expectancies else 0.0
    fold_std = (sum((value - fold_mean) ** 2 for value in fold_expectancies) / (len(fold_expectancies) - 1)) ** 0.5 if len(fold_expectancies) > 1 else 0.0
    return {
        'n_trades': len(returns),
        'folds_evaluated': fold_count,
        'folds_with_trades': folds_with_trades,
        'positive_folds': sum(value > 0 for value in fold_expectancies),
        'negative_folds': sum(value < 0 for value in fold_expectancies),
        'expectancy_r': mean_return,
        'expectancy_std_r': std_return,
        'fold_expectancy_std_r': fold_std,
        'total_r': sum(returns),
        'profit_factor': gross_wins / gross_losses if gross_losses else (float('inf') if gross_wins else 0.0),
        'win_rate': wins / len(returns) if returns else 0.0,
        'max_drawdown_r': max_dd,
        'max_fold_drawdown_r': max_fold_dd,
        'mean_fold_expectancy_r': sum(fold_expectancies) / len(fold_expectancies) if fold_expectancies else 0.0,
        'mean_fold_equity_end': sum(final_equities) / len(final_equities) if final_equities else 0.0,
        'costs_complete': costs_complete,
        'fold_expectancies_r': fold_expectancies,
    }


def _plateau_for_strategy(quote_bars, instrument, strategy, snapshot_factory,
                          cost_profile, validation_start, validation_stop, *,
                          cooldown_bars=0, context=None, execution_options=None):
    """Evaluate a deterministic +/-10% one-factor grid on validation only."""
    baseline_params = {key: value for key, value in vars(strategy).items()
                       if isinstance(value, (int, float)) and not isinstance(value, bool)}
    if not baseline_params:
        return {'status': 'NOT_CONFIGURED', 'plateau_pass': None,
                'reason': 'strategy exposes no numeric instance parameters'}

    def evaluate(candidate):
        run = run_multi_strategy_backtest(
            quote_bars, instrument, [candidate], snapshot_factory, cost_profile,
            context=context, start_index=validation_start, stop_index=validation_stop,
            cooldown_bars=cooldown_bars, execution_options=execution_options,
        )
        result = run['strategies'][candidate.strategy_id]
        trades = [float(row['net_r']) for row in result['trades']]
        return sum(trades) / len(trades) if trades else 0.0

    baseline = evaluate(deepcopy(strategy))
    variants = [{'params': dict(baseline_params), 'expectancy_r': baseline}]
    tested = []
    for key, original in baseline_params.items():
        for multiplier in (0.9, 1.1):
            value = original * multiplier
            if isinstance(original, int):
                value = max(1, int(round(value)))
            clone = deepcopy(strategy)
            setattr(clone, key, value)
            params = {name: getattr(clone, name) for name in baseline_params}
            expectancy = evaluate(clone)
            variants.append({'params': params, 'expectancy_r': expectancy})
            tested.append({'parameter': key, 'value': value, 'expectancy_r': expectancy})
    result = plateau_test(baseline_params, variants, min_relative_to_best=0.75,
                          min_neighbours=2)
    result.update({'status': 'COMPLETED', 'baseline_expectancy_r': baseline,
                   'grid': tested, 'evaluation_split': 'validation_only',
                   'perturbation': '+/-10% one parameter at a time'})
    return result


def run_multi_strategy_walk_forward(
    quote_bars, instrument, strategies, snapshot_factory, cost_profile, *,
    train_size, validation_size, test_size, step=None, embargo_bars=0,
    cooldown_bars=0, context=None, execution_options=None,
):
    """Compare frozen strategies on identical expanding walk-forward OOS folds.

    Train and validation windows define chronological fold boundaries only;
    no strategy or parameter is fitted/selected on these windows. An embargo
    is applied before each OOS test window. Each fold starts with reset equity.
    """
    strategies = _validate_strategy_set(strategies)
    if not isinstance(embargo_bars, int) or embargo_bars < 0:
        raise ValueError('embargo_bars must be a non-negative integer')
    splits = chronological_walk_forward_splits(
        len(quote_bars), train_size=train_size, validation_size=validation_size,
        test_size=test_size, step=step,
    )
    fold_rows = []
    per_strategy = {strategy.strategy_id: [] for strategy in strategies}
    in_sample_by_strategy = {strategy.strategy_id: [] for strategy in strategies}
    plateau_by_strategy = {strategy.strategy_id: [] for strategy in strategies}
    timestamp_values = [datetime.fromtimestamp(float(row['timestamp']), timezone.utc)
                        if not isinstance(row['timestamp'], datetime) else row['timestamp']
                        for row in quote_bars]
    timestamp_integrity = validate_timestamp_integrity(timestamp_values)
    dst_checks = {}
    for day, zone, start, end in (
        ('2026-01-15', 'Europe/Warsaw', '09:00', '10:00'),
        ('2026-07-15', 'Europe/Warsaw', '09:00', '10:00'),
    ):
        utc_start, utc_end = session_window_utc(day, zone, start, end)
        dst_checks[day] = {'start_utc': utc_start.isoformat(), 'end_utc': utc_end.isoformat()}
    for fold_number, (train, validation, test) in enumerate(splits, 1):
        # Expanding IS run is diagnostic only; strategy parameters remain frozen.
        is_result = run_multi_strategy_backtest(
            quote_bars, instrument, strategies, snapshot_factory, cost_profile,
            context=context, start_index=0, stop_index=train.stop,
            cooldown_bars=cooldown_bars, execution_options=execution_options,
        )
        for strategy_id, strategy_result in is_result['strategies'].items():
            in_sample_by_strategy[strategy_id].append((fold_number, strategy_result))
        for strategy in strategies:
            plateau_by_strategy[strategy.strategy_id].append((fold_number, _plateau_for_strategy(
                quote_bars, instrument, strategy, snapshot_factory, cost_profile,
                validation.start, validation.stop, cooldown_bars=cooldown_bars,
                context=context, execution_options=execution_options,
            )))
        test_start = test.start + embargo_bars
        test_stop = test.stop
        if test_start >= test_stop - 1:
            continue
        result = run_multi_strategy_backtest(
            quote_bars, instrument, strategies, snapshot_factory, cost_profile,
            context=context, start_index=test_start, stop_index=test_stop,
            cooldown_bars=cooldown_bars, execution_options=execution_options,
        )
        fold_strategies = result['strategies']
        for strategy_id, strategy_result in fold_strategies.items():
            per_strategy[strategy_id].append((fold_number, strategy_result))
        first_ts = _as_utc_timestamp(quote_bars[test_start]['timestamp']).isoformat()
        last_ts = _as_utc_timestamp(quote_bars[test_stop - 1]['timestamp']).isoformat()
        fold_regime_metrics = {}
        regime_names = ('TREND', 'RANGE', 'HIGH_VOLATILITY', 'LOW_VOLATILITY',
                        'TRANSITION', 'UNKNOWN')
        for strategy_id, oos_strategy_result in fold_strategies.items():
            is_strategy_result = is_result['strategies'][strategy_id]
            fold_regime_metrics[strategy_id] = {}
            for regime in regime_names:
                is_values = [float(trade['net_r']) for trade in is_strategy_result.get('trades', [])
                             if trade.get('market_regime') == regime]
                oos_values = [float(trade['net_r']) for trade in oos_strategy_result.get('trades', [])
                              if trade.get('market_regime') == regime]
                is_expectancy = sum(is_values) / len(is_values) if is_values else None
                oos_expectancy = sum(oos_values) / len(oos_values) if oos_values else None
                wfe = (calculate_wfe(is_expectancy, oos_expectancy)
                       if is_expectancy is not None and oos_expectancy is not None else None)
                fold_regime_metrics[strategy_id][regime] = {
                    'is_n_trades': len(is_values), 'is_expectancy_r': is_expectancy,
                    'oos_n_trades': len(oos_values), 'oos_expectancy_r': oos_expectancy,
                    'wfe': wfe,
                }
        fold_rows.append({
            'fold': fold_number,
            'train': {'start': train.start, 'stop': train.stop},
            'validation': {'start': validation.start, 'stop': validation.stop},
            'test': {'start': test_start, 'stop': test_stop,
                     'first_timestamp': first_ts, 'last_timestamp': last_ts},
            'strategies': fold_strategies,
            'regime_metrics': fold_regime_metrics,
        })

    robustness = {}
    critic = PostBacktestCritic()
    for strategy_id, oos_rows in per_strategy.items():
        is_rows = dict(in_sample_by_strategy[strategy_id])
        wfe_rows = []
        oos_trade_records = []
        for fold_number, oos_result in oos_rows:
            is_result = is_rows.get(fold_number, {})
            is_values = [float(trade['net_r']) for trade in is_result.get('trades', [])]
            oos_values = [float(trade['net_r']) for trade in oos_result.get('trades', [])]
            if is_values and oos_values:
                wfe_rows.append({'fold': fold_number,
                                 **calculate_wfe(sum(is_values) / len(is_values),
                                                 sum(oos_values) / len(oos_values))})
            oos_trade_records.extend({
                'net_r': float(trade['net_r']), 'atr': float(trade.get('atr', 0.0)),
                'price': float(trade['entry_price']),
                'risk_price': float(trade.get('risk_price', 0.0)),
            } for trade in oos_result.get('trades', []))
        summary = _summarize_strategy_folds(oos_rows)
        wfe_aggregate = {'folds': wfe_rows, **summarize_wfe(wfe_rows)}
        monte_carlo = monte_carlo_stress(oos_trade_records, iterations=1000, seed=17) if oos_trade_records else {
            'iterations': 0, 'status': 'NOT_RUN_NO_OOS_TRADES', 'dynamic_atr_slippage': True,
        }
        plateau_rows = [row for _, row in plateau_by_strategy[strategy_id]]
        plateau = {'status': 'COMPLETED' if plateau_rows else 'NOT_RUN',
                   'folds': [{'fold': fold, **row} for fold, row in plateau_by_strategy[strategy_id]],
                   'passing_folds': sum(bool(row.get('plateau_pass')) for row in plateau_rows),
                   'evaluated_folds': len(plateau_rows),
                   'pass': bool(plateau_rows and sum(bool(row.get('plateau_pass')) for row in plateau_rows) / len(plateau_rows) >= 0.5)}
        critic_metrics = {
            'expectancy_r': summary['expectancy_r'],
            'profit_factor': summary['profit_factor'] if isfinite(summary['profit_factor']) else 999.0,
            'max_drawdown_r': summary['max_drawdown_r'],
            'wfe': wfe_aggregate['median_wfe'],
            'wfe_pass_ratio': wfe_aggregate['pass_ratio'],
            'positive_fold_ratio': (summary['positive_folds'] / summary['folds_with_trades']
                                    if summary['folds_with_trades'] else 0.0),
        }
        critic_result = critic.evaluate(critic_metrics)
        costs_complete = bool(summary['costs_complete'])
        if not costs_complete:
            if critic_result['verdict'] == 'PASS':
                critic_result['verdict'] = 'REVISE'
            critic_result['reasons'].append('execution_costs_incomplete')
        monte_carlo['stress_assumptions'] = {
            'slippage_base_bps_per_side': 0.2,
            'atr_slippage_factor': 10.0,
            'slippage_cap_bps_per_side': 25.0,
            'random_multiplier_range': [1.0, 2.0],
            'seed': 17,
            'empirical_calibration': False,
        }
        robustness[strategy_id] = {
            'wfe': wfe_aggregate, 'plateau': plateau, 'monte_carlo': monte_carlo,
            'critic': critic_result,
            'data_integrity': {'timestamp_integrity': timestamp_integrity,
                               'dst_session_checks': dst_checks},
            'in_sample_fold_count': len(in_sample_by_strategy[strategy_id]),
        }

    return {
        'instrument': instrument,
        'robustness': robustness,
        'methodology': {
            'timestamp_integrity': {'pass': timestamp_integrity, 'timezone': 'UTC',
                                    'strictly_increasing': True},
            'dst_session_checks': {'pass': len(dst_checks) == 2, 'windows': dst_checks,
                                   'timezone': 'Europe/Warsaw'},
            'type': 'frozen_multi_strategy_walk_forward',
            'train_size': train_size,
            'validation_size': validation_size,
            'test_size': test_size,
            'step': step or test_size,
            'embargo_bars': embargo_bars,
            'strategies_fitted_or_selected': False,
            'same_oos_bars_and_cost_profile_for_all_strategies': True,
            'equity_reset_per_fold': True,
            'in_sample_diagnostics_are_not_used_for_parameter_fitting': True,
            'purge_embargo_note': 'embargo_bars applied before each OOS test; label-horizon purge is caller/data-preparation responsibility',
            'costs_complete': all(
                bool(result['costs_complete'])
                for rows in per_strategy.values() for _, result in rows
            ) if per_strategy else False,
        },
        'folds': fold_rows,
        'summary': {
            strategy_id: _summarize_strategy_folds(rows)
            for strategy_id, rows in per_strategy.items()
        },
    }



def run_strategy_selector_walk_forward(
    quote_bars, instrument, strategies, snapshot_factory, cost_profile, *,
    train_size, validation_size, test_size, step=None, embargo_bars=0,
    cooldown_bars=0, context=None, execution_options=None, selector_options=None,
    cost_mode='disabled',
):
    """Select a frozen strategy for the current market regime using prior OOS only.

    The current fold's regime is read at the first OOS decision bar. Candidate
    statistics are filtered to that same regime and strictly earlier OOS folds.
    No current-fold result participates in its own selection.
    """
    from strategy_selector import select_strategy_for_instrument

    if cost_mode != 'disabled':
        raise ValueError('strategy selection is locked to cost_mode=disabled until all current costs have a reliable source')
    effective_bars = quote_bars
    effective_cost_profile = cost_profile
    effective_execution_options = dict(execution_options or {})
    if cost_mode == 'disabled':
        effective_bars = midpoint_execution_bars(quote_bars)
        effective_cost_profile = {
            'commission_bps_per_side': 0.0,
            'financing_daily_pct': {'long': 0.0, 'short': 0.0},
            'spread_is_broker_actual': False,
            'spread_source': 'disabled; midpoint execution',
            'financing_source': 'disabled',
            'quote_source': 'midpoint cost-neutral research mode',
        }
        effective_execution_options['cost_mode'] = 'disabled'
        effective_execution_options['slippage_bps_per_side'] = 0.0

    effective_step = test_size if step is None else step
    if effective_step < test_size:
        raise ValueError('selector walk-forward requires step >= test_size to prevent overlapping OOS selection history')
    candidate_report = run_multi_strategy_walk_forward(
        effective_bars, instrument, strategies, snapshot_factory, effective_cost_profile,
        train_size=train_size, validation_size=validation_size, test_size=test_size,
        step=step, embargo_bars=embargo_bars, cooldown_bars=cooldown_bars,
        context=context, execution_options=effective_execution_options,
    )
    selections, selected_oos, regime_history = [], [], []
    strategy_ids = [strategy.strategy_id for strategy in strategies]
    regime_tracker = RegimeHysteresis(confirm_bars=2)
    processed_regime_index = -1
    for index, fold in enumerate(candidate_report['folds']):
        test_start = int(fold['test']['start'])
        # Advance regime state using only snapshots available up to this fold's
        # first OOS decision point. This includes historical warm-up bars only.
        for bar_index in range(processed_regime_index + 1, test_start + 1):
            snapshot = snapshot_factory(bar_index)
            regime_tracker.update(instrument, classify_market_regime(snapshot))
        processed_regime_index = max(processed_regime_index, test_start)
        active_regime = regime_tracker.active_regime(instrument)

        prior = candidate_report['folds'][:index]
        prior_metrics = {}
        for strategy_id in strategy_ids:
            regime_rows = []
            for prior_fold in prior:
                prior_result = prior_fold['strategies'][strategy_id]
                matching_trades = [trade for trade in prior_result.get('trades', [])
                                   if trade.get('market_regime') == active_regime]
                regime_result = dict(prior_result)
                regime_result['trades'] = matching_trades
                regime_rows.append((prior_fold['fold'], regime_result))
            candidate_summary = _summarize_strategy_folds(regime_rows)
            regime_wfe = []
            for prior_fold in prior:
                item = (prior_fold.get('regime_metrics', {}).get(strategy_id, {})
                        .get(active_regime, {}).get('wfe'))
                if item and item.get('eligible') and item.get('wfe') is not None:
                    regime_wfe.append(float(item['wfe']))
            candidate_summary['wfe_eligible_folds'] = len(regime_wfe)
            candidate_summary['wfe_pass_ratio'] = (
                sum(value > 0.50 for value in regime_wfe) / len(regime_wfe)
                if regime_wfe else None)
            prior_metrics[strategy_id] = candidate_summary

        if active_regime in SELECTABLE_REGIMES:
            decision = select_strategy_for_instrument(
                instrument, prior_metrics, **dict(selector_options or {}),
            )
        else:
            decision = {
                'instrument': instrument, 'decision': 'NO_STRATEGY',
                'selected_strategy_id': None, 'rejected_candidates': {},
                'selection_policy': {'reason': f'non_selectable_regime:{active_regime}'},
            }
        chosen = decision['selected_strategy_id']
        selected_result = fold['strategies'].get(chosen) if chosen else None
        matching_oos_trades = ([trade for trade in selected_result.get('trades', [])
                                if trade.get('market_regime') == active_regime]
                               if selected_result else [])
        regime_oos_result = None
        if selected_result is not None:
            regime_oos_result = dict(selected_result)
            regime_oos_result['trades'] = matching_oos_trades
            regime_oos_result['n_trades'] = len(matching_oos_trades)
            regime_oos_result['market_regime'] = active_regime
            if matching_oos_trades:
                regime_oos_result['expectancy_r'] = sum(float(t['net_r']) for t in matching_oos_trades) / len(matching_oos_trades)
            else:
                regime_oos_result['expectancy_r'] = 0.0
            selected_oos.append((fold['fold'], regime_oos_result))
        selected_metrics = prior_metrics.get(chosen, {}) if chosen else {}
        costs_complete = bool(selected_metrics.get('costs_complete', False)) if chosen else False
        selection_status = 'NO_STRATEGY'
        if chosen:
            selection_status = ('RESEARCH_SELECTED_COSTS_DISABLED' if cost_mode == 'disabled'
                                else 'RESEARCH_SELECTED' if costs_complete
                                else 'PROVISIONAL_COSTS_INCOMPLETE')
        selections.append({
            'fold': fold['fold'],
            'market_regime': active_regime,
            'selection_history_folds': [row['fold'] for row in prior],
            'selection_history_regime_trade_counts': {
                strategy_id: sum(
                    len([trade for trade in row['strategies'][strategy_id].get('trades', [])
                         if trade.get('market_regime') == active_regime])
                    for row in prior
                ) for strategy_id in strategy_ids
            },
            'selection': decision,
            'selection_status': selection_status,
            'costs_complete': costs_complete,
            'deployment_eligible': False,
            'oos_strategy_id': chosen,
            'oos_result': selected_result,
            'oos_regime_result': regime_oos_result,
        })
        regime_history.append({'fold': fold['fold'], 'market_regime': active_regime,
                               'selected_strategy_id': chosen})
    return {
        'instrument': instrument,
        'cost_mode': cost_mode,
        'candidate_report': candidate_report,
        'methodology': {
            'type': 'sequential_prior_oos_regime_aware_strategy_selection',
            'selection_uses_only_strictly_prior_oos_folds': True,
            'current_oos_fold_used_for_its_own_selection': False,
            'per_instrument': True,
            'per_market_regime': True,
            'regime_selection_point': 'first OOS decision bar of each fold',
            'regime_hysteresis_confirm_bars': 2,
            'prior_candidate_trades_filtered_to_same_regime': True,
            'oos_summary_scope': 'selected_strategy_trades_in_fold_start_regime_only',
            'no_strategy_allowed': True,
            'deployment_eligible': False,
            'cost_mode': cost_mode,
            'candidate_report': candidate_report['methodology'],
        },
        'regime_history': regime_history,
        'selections': selections,
        'selected_oos_summary': _summarize_strategy_folds(selected_oos),
        'no_strategy_folds': sum(row['oos_strategy_id'] is None for row in selections),
    }
