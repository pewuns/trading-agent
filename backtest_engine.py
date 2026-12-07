"""Deterministic, timestamp-aware primitives shared by historical research tools.

All timestamps must describe UTC instants (aware datetimes or epoch seconds).
A timeframe bar is usable only at its explicit ``available_at`` close time.
"""
from bisect import bisect_right
from datetime import datetime, timezone
from typing import NamedTuple
import math


class IndexSplit(NamedTuple):
    start: int
    stop: int


def _utc(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime):
        raise TypeError('timestamp must be datetime, ISO string, or epoch seconds')
    if value.tzinfo is None:
        raise ValueError('timestamp must be timezone-aware')
    return value.astimezone(timezone.utc)


def align_timeframes_at(timeframes, decision_at):
    """Return the latest completed bar per timeframe, never a future/incomplete bar."""
    decision = _utc(decision_at)
    aligned = {}
    for name, bars in timeframes.items():
        ordered = sorted(bars, key=lambda bar: _utc(bar['available_at']))
        available = [_utc(bar['available_at']) for bar in ordered]
        idx = bisect_right(available, decision) - 1
        aligned[name] = ordered[idx] if idx >= 0 else None
    return aligned


def filter_closed_ohlcv(data, duration_seconds, decision_at):
    """Return aligned OHLCV arrays containing only bars closed by decision_at.

    Source timestamps are interpreted as the bar's opening time. ``volumes``
    is optional, but when present and non-empty it must be aligned as well.
    """
    if not isinstance(data, dict):
        return None
    try:
        duration = float(duration_seconds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('duration_seconds must be a positive finite number') from exc
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('duration_seconds must be a positive finite number')
    decision = _utc(decision_at).timestamp()

    required = ('timestamps', 'opens', 'highs', 'lows', 'prices')
    if any(not isinstance(data.get(field), (list, tuple)) for field in required):
        return None
    lengths = [len(data[field]) for field in required]
    volumes = data.get('volumes')
    if isinstance(volumes, (list, tuple)) and volumes:
        lengths.append(len(volumes))
    count = min(lengths)

    closed_indices = []
    for index in range(count):
        try:
            value = data['timestamps'][index]
            try:
                start = datetime.fromtimestamp(float(value), tz=timezone.utc)
            except (TypeError, ValueError, OverflowError):
                start = _utc(value)
            if start.timestamp() + duration <= decision:
                closed_indices.append(index)
        except (TypeError, ValueError, OverflowError, OSError):
            continue

    if not closed_indices:
        return None
    filtered = dict(data)
    aligned_fields = (*required, 'volumes')
    for field in aligned_fields:
        values = data.get(field)
        if isinstance(values, (list, tuple)):
            filtered[field] = [values[index] for index in closed_indices if index < len(values)]
    return filtered


def simulate_trade(bars, signal_index, direction, stop_loss, take_profit, *,
                   max_bars=96, spread_abs=0.0, commission_abs=0.0,
                   slippage_abs=0.0, financing_abs=0.0):
    """Simulate a trade entering at the NEXT bar open with conservative fills.

    Costs use absolute price units: spread_abs is the full spread,
    slippage_abs and commission_abs apply per side, and financing_abs is total.
    Stop wins if both stop and target occur in one OHLC bar.
    Gaps through a stop are filled at the worse opening price, not at the stop.
    """
    if direction not in ('LONG', 'SHORT'):
        raise ValueError('direction must be LONG or SHORT')
    entry_index = signal_index + 1
    if entry_index >= len(bars):
        return {'outcome': 'invalid', 'gross_r': 0.0, 'net_r': 0.0}
    next_bar = bars[entry_index]
    spread = max(0.0, float(spread_abs))
    half_spread = spread / 2.0
    slip = max(0.0, float(slippage_abs))
    commission = max(0.0, float(commission_abs))
    financing = max(0.0, float(financing_abs))
    raw_entry = float(next_bar['open'])
    entry = raw_entry + half_spread + slip if direction == 'LONG' else raw_entry - half_spread - slip
    stop_loss, take_profit = float(stop_loss), float(take_profit)
    # R is measured against the planned stop from the raw market entry.
    # Spread/slippage are then charged once through the execution prices.
    risk = abs(raw_entry - stop_loss)
    if risk <= 0 or not math.isfinite(risk):
        return {'outcome': 'invalid', 'gross_r': 0.0, 'net_r': 0.0}

    outcome, raw_exit = 'timeout', float(bars[min(entry_index + max_bars - 1, len(bars) - 1)]['close'])
    last_index = min(entry_index + max_bars, len(bars))
    for bar in bars[entry_index:last_index]:
        op, hi, lo = float(bar['open']), float(bar['high']), float(bar['low'])
        if direction == 'LONG':
            stop_hit, target_hit = lo <= stop_loss, hi >= take_profit
            if stop_hit:
                outcome, raw_exit = 'loss', min(op, stop_loss)
                break
            if target_hit:
                outcome, raw_exit = 'win', take_profit
                break
        else:
            stop_hit, target_hit = hi >= stop_loss, lo <= take_profit
            if stop_hit:
                outcome, raw_exit = 'loss', max(op, stop_loss)
                break
            if target_hit:
                outcome, raw_exit = 'win', take_profit
                break

    exit_price = raw_exit - half_spread - slip if direction == 'LONG' else raw_exit + half_spread + slip
    gross = (raw_exit - raw_entry) / risk if direction == 'LONG' else (raw_entry - raw_exit) / risk
    costs_r = (spread + 2 * slip + 2 * commission + financing) / risk
    net = gross - costs_r
    return {
        'outcome': outcome, 'entry_index': entry_index, 'entry_price': entry,
        'exit_price': exit_price, 'gross_r': gross, 'costs_r': costs_r,
        'net_r': net, 'bars_held': min(max_bars, len(bars) - entry_index),
    }


def chronological_walk_forward_splits(n_rows, *, train_size, validation_size,
                                      test_size, step=None):
    """Expanding chronological train/validation/test windows using half-open indices."""
    sizes = (n_rows, train_size, validation_size, test_size)
    if any(not isinstance(value, int) or value < 0 for value in sizes):
        raise ValueError('row counts and split sizes must be non-negative integers')
    if min(train_size, validation_size, test_size) <= 0:
        raise ValueError('train, validation and test sizes must be positive')
    step = test_size if step is None else step
    if not isinstance(step, int) or step <= 0:
        raise ValueError('step must be a positive integer')
    splits = []
    train_end = train_size
    while train_end + validation_size + test_size <= n_rows:
        val_end = train_end + validation_size
        test_end = val_end + test_size
        splits.append((IndexSplit(0, train_end), IndexSplit(train_end, val_end),
                       IndexSplit(val_end, test_end)))
        train_end += step
    return splits


def midpoint_execution_bars(bars):
    """Return midpoint OHLC bars with bid=ask; preserves timestamps and row order."""
    result = []
    for bar in bars:
        row = {'timestamp': float(bar['timestamp'])}
        for field in ('open', 'high', 'low', 'close'):
            bid, ask = float(bar[f'bid_{field}']), float(bar[f'ask_{field}'])
            if not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask):
                raise ValueError(f'invalid or crossed BID/ASK {field} quote')
            mid = (bid + ask) / 2.0
            row[f'bid_{field}'] = mid
            row[f'ask_{field}'] = mid
        result.append(row)
    return result


def simulate_portfolio(bars, signals, cost_profile, *, max_bars=96,
                       slippage_bps_per_side=None, daily_loss_limit_r=2.0,
                       max_trades_per_day=3, eod_close=True, weekend_close=True,
                       session_timezone='Europe/Warsaw', eod_close_hour=22,
                       eod_close_minute=30, friday_close_hour=21,
                       friday_close_minute=30, rollover_hour_utc=22,
                       triple_rollover_weekday=None, bar_seconds=3600,
                       initial_equity=1000.0, risk_per_trade_pct=1.0,
                       position_manager=None, close_at_end_of_data=True,
                       cost_mode='disabled'):
    """Simulate one instrument with executable BID/ASK fills and account guardrails.

    ``signals`` maps a bar index to {direction, stop_loss, take_profit} and may
    override ``max_bars`` with a per-signal ``max_holding_bars``; explicit
    ``None`` disables the bar-count exit for strategies that rely on session exits. Entries
    occur at the next bar open. Stops/targets are evaluated on executable-side
    OHLC; stop wins ambiguous bars and gaps fill at the worse open. An optional
    Partial targets can close a configured fraction and optionally move the
    remaining stop to entry; financing and commission are allocated by fraction.
    ``position_manager`` callback can request strategy-specific early exits;
    actual fills still use the executable-side bar close. Default ``cost_mode``
    is disabled: execution uses midpoint OHLC and excludes spread, commission,
    slippage and financing. The legacy cost-inclusive path is explicit opt-in.
    ``costs_complete`` remains false until every real cost source is calibrated.
    PnL is reported in R, not account currency; FX conversion is not modeled.
    """
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    if cost_mode not in ('included', 'disabled'):
        raise ValueError("cost_mode must be 'included' or 'disabled'")
    if cost_mode == 'disabled':
        cost_profile = {
            'commission_bps_per_side': 0.0,
            'financing_daily_pct': {'long': 0.0, 'short': 0.0},
            'spread_is_broker_actual': False,
            'spread_source': 'disabled; midpoint execution',
            'financing_source': 'disabled',
            'quote_source': 'midpoint cost-neutral research mode',
        }
        slippage_bps_per_side = 0.0
    if not isinstance(cost_profile, dict) or not isinstance(cost_profile.get('financing_daily_pct'), dict):
        raise ValueError('cost_profile must contain financing_daily_pct for long and short')
    commission_bps = float(cost_profile.get('commission_bps_per_side', 0.0))
    if commission_bps < 0 or not math.isfinite(commission_bps):
        raise ValueError('commission_bps_per_side must be finite and non-negative')
    if slippage_bps_per_side is not None:
        slippage_bps_per_side = float(slippage_bps_per_side)
        if slippage_bps_per_side < 0 or not math.isfinite(slippage_bps_per_side):
            raise ValueError('slippage_bps_per_side must be finite and non-negative')
    if daily_loss_limit_r is not None and daily_loss_limit_r <= 0:
        raise ValueError('daily_loss_limit_r must be positive or None')
    if max_trades_per_day is not None and max_trades_per_day < 1:
        raise ValueError('max_trades_per_day must be positive or None')
    if not isinstance(close_at_end_of_data, bool):
        raise ValueError('close_at_end_of_data must be boolean')

    initial_equity, risk_per_trade_pct = float(initial_equity), float(risk_per_trade_pct)
    if not math.isfinite(initial_equity) or initial_equity <= 0 or not math.isfinite(risk_per_trade_pct) or not 0 < risk_per_trade_pct <= 100:
        raise ValueError('initial_equity must be positive and risk_per_trade_pct in (0, 100]')
    equity, peak_equity, max_drawdown_pct = initial_equity, initial_equity, 0.0
    equity_curve = [{'trade': 0, 'equity': initial_equity}]
    tz = ZoneInfo(session_timezone)
    previous_ts = None
    for quote_bar in bars:
        quote_ts = float(quote_bar['timestamp'])
        if not math.isfinite(quote_ts) or (previous_ts is not None and quote_ts <= previous_ts):
            raise ValueError('BID/ASK bars must have strictly increasing finite timestamps')
        previous_ts = quote_ts
        for field in ('open', 'high', 'low', 'close'):
            bid_value, ask_value = float(quote_bar[f'bid_{field}']), float(quote_bar[f'ask_{field}'])
            if not (math.isfinite(bid_value) and math.isfinite(ask_value) and 0 < bid_value <= ask_value):
                raise ValueError(f'invalid or crossed BID/ASK {field} quote')
    if cost_mode == 'disabled':
        bars = midpoint_execution_bars(bars)
    financing_rates = cost_profile['financing_daily_pct']
    trades, position = [], None
    daily_pnl, daily_count = {}, {}
    blocked_loss = blocked_count = 0
    slip_rate = (slippage_bps_per_side or 0.0) / 10000.0
    spread_is_broker_actual = bool(cost_profile.get('spread_is_broker_actual', False))
    costs_complete = cost_mode != 'disabled' and slippage_bps_per_side is not None and spread_is_broker_actual

    def quote(bar, side, field):
        key = f'{side}_{field}'
        if key not in bar:
            raise ValueError(f'BID/ASK data required; missing {key}')
        value = float(bar[key])
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f'invalid executable quote {key}')
        return value

    def local_close_reason(close_ts):
        local = datetime.fromtimestamp(close_ts, timezone.utc).astimezone(tz)
        if weekend_close and local.weekday() == 4 and (local.hour, local.minute) >= (friday_close_hour, friday_close_minute):
            return 'weekend'
        if eod_close and local.weekday() < 5 and (local.hour, local.minute) >= (eod_close_hour, eod_close_minute):
            return 'eod'
        return None

    def rollover_events(start_ts, end_ts):
        if end_ts <= start_ts:
            return []
        first = datetime.fromtimestamp(start_ts, timezone.utc).date() - timedelta(days=1)
        last = datetime.fromtimestamp(end_ts, timezone.utc).date() + timedelta(days=1)
        events = []
        day = first
        while day <= last:
            boundary = datetime(day.year, day.month, day.day, rollover_hour_utc, tzinfo=timezone.utc).timestamp()
            if start_ts < boundary <= end_ts:
                multiplier = 3 if triple_rollover_weekday is not None and day.weekday() == int(triple_rollover_weekday) else 1
                events.append(multiplier)
            day += timedelta(days=1)
        return events

    def partial_close(index, bar, raw_exit, close_ts):
        """Realize one partial tranche; the remaining tranche keeps its own costs."""
        position_ref = position
        direction = position_ref['direction']
        fraction = min(position_ref['partial_fraction'], position_ref['remaining_fraction'])
        exit_exec = raw_exit * (1.0 - slip_rate if direction == 'LONG' else 1.0 + slip_rate)
        gross = ((exit_exec - position_ref['entry_price']) if direction == 'LONG'
                 else (position_ref['entry_price'] - exit_exec)) * fraction
        commission = commission_bps / 10000.0 * (position_ref['entry_price'] + exit_exec) * fraction
        financing = position_ref['financing_cost'] * fraction / position_ref['remaining_fraction']
        position_ref['partial_gross_pnl'] += gross
        position_ref['partial_commission_cost'] += commission
        position_ref['partial_financing_cost'] += financing
        position_ref['financing_cost'] -= financing
        position_ref['partial_exits'].append({
            'index': index, 'price': exit_exec, 'fraction': fraction,
            'gross_pnl_price': gross, 'commission_cost': commission,
            'financing_cost': financing,
        })
        position_ref['remaining_fraction'] -= fraction
        position_ref['partial_hit'] = True
        if position_ref['move_stop_to_entry_after_partial']:
            position_ref['stop_loss'] = position_ref['entry_price']

    def close_position(index, bar, raw_exit, reason, close_ts):
        nonlocal position, equity, peak_equity, max_drawdown_pct
        direction = position['direction']
        fraction = position['remaining_fraction']
        exit_exec = raw_exit * (1.0 - slip_rate if direction == 'LONG' else 1.0 + slip_rate)
        gross_remaining = ((exit_exec - position['entry_price']) if direction == 'LONG'
                           else (position['entry_price'] - exit_exec)) * fraction
        commission_remaining = commission_bps / 10000.0 * (position['entry_price'] + exit_exec) * fraction
        gross_pnl = position['partial_gross_pnl'] + gross_remaining
        commission = position['partial_commission_cost'] + commission_remaining
        financing = position['partial_financing_cost'] + position['financing_cost']
        net_pnl = gross_pnl - commission - financing
        net_r = net_pnl / position['risk']
        account_pnl = net_r * position['risk_budget']
        equity += account_pnl
        peak_equity = max(peak_equity, equity)
        max_drawdown_pct = max(max_drawdown_pct, (peak_equity - equity) / peak_equity * 100.0 if peak_equity else 0.0)
        equity_curve.append({'trade': len(trades) + 1, 'equity': equity})
        day_key = datetime.fromtimestamp(close_ts, timezone.utc).astimezone(tz).date().isoformat()
        daily_pnl[day_key] = daily_pnl.get(day_key, 0.0) + net_r
        trades.append({
            'direction': direction, 'signal_index': position['signal_index'],
            'entry_index': position['entry_index'], 'exit_index': index,
            'entry_price': position['entry_price'], 'exit_price': exit_exec,
            'stop_loss': position['stop_loss'], 'take_profit': position['take_profit'],
            'exit_reason': reason, 'gross_pnl_price': gross_pnl,
            'commission_cost': commission, 'financing_cost': financing,
            'slippage_bps_per_side': slippage_bps_per_side,
            'rollover_count': position['rollover_count'], 'net_pnl_price': net_pnl,
            'net_r': net_r, 'account_pnl': account_pnl, 'risk_budget': position['risk_budget'],
            'atr': position.get('atr', 0.0), 'risk_price': position['risk'],
            'equity_after': equity, 'bars_held': index - position['entry_index'] + 1,
            'max_holding_bars': position['max_holding_bars'],
            'partial_exits': position['partial_exits'],
            'remaining_fraction_at_final_exit': fraction,
            'costs_complete': costs_complete, 'cost_mode': cost_mode,
            'quote_source': cost_profile.get('quote_source', 'historical BID/ASK bars'),
        })
        position = None

    for index, bar in enumerate(bars):
        ts = float(bar['timestamp'])
        close_ts = ts + bar_seconds
        # First accrue financing at each broker rollover crossed while position is open.
        if position is not None:
            for multiplier in rollover_events(position['last_timestamp'], close_ts):
                rate = float(financing_rates['long' if position['direction'] == 'LONG' else 'short'])
                position['financing_cost'] += -position['entry_price'] * rate / 100.0 * multiplier * position['remaining_fraction']
                position['rollover_count'] += multiplier
            position['last_timestamp'] = close_ts

            direction = position['direction']
            if direction == 'LONG':
                op, hi, lo = (quote(bar, 'bid', k) for k in ('open', 'high', 'low'))
                stop_hit, target_hit = lo <= position['stop_loss'], hi >= position['take_profit']
                partial_hit = (position['partial_take_profit'] is not None
                               and not position['partial_hit'] and hi >= position['partial_take_profit'])
                if stop_hit:
                    close_position(index, bar, min(op, position['stop_loss']), 'stop_loss', close_ts)
                elif partial_hit:
                    partial_price = max(op, position['partial_take_profit'])
                    partial_close(index, bar, partial_price, close_ts)
                elif target_hit:
                    close_position(index, bar, position['take_profit'], 'take_profit', close_ts)
            else:
                op, hi, lo = (quote(bar, 'ask', k) for k in ('open', 'high', 'low'))
                stop_hit, target_hit = hi >= position['stop_loss'], lo <= position['take_profit']
                partial_hit = (position['partial_take_profit'] is not None
                               and not position['partial_hit'] and lo <= position['partial_take_profit'])
                if stop_hit:
                    close_position(index, bar, max(op, position['stop_loss']), 'stop_loss', close_ts)
                elif partial_hit:
                    partial_price = min(op, position['partial_take_profit'])
                    partial_close(index, bar, partial_price, close_ts)
                elif target_hit:
                    close_position(index, bar, position['take_profit'], 'take_profit', close_ts)

            if position is not None and position_manager is not None:
                decision = position_manager(dict(position), index, bar)
                if decision is not None and getattr(getattr(decision, 'action', None), 'value', None) == 'CLOSE':
                    raw_exit = quote(bar, 'bid' if direction == 'LONG' else 'ask', 'close')
                    close_position(index, bar, raw_exit, decision.reason, close_ts)

            if (position is not None and position['max_holding_bars'] is not None
                    and index - position['entry_index'] + 1 >= position['max_holding_bars']):
                raw_exit = quote(bar, 'bid' if direction == 'LONG' else 'ask', 'close')
                close_position(index, bar, raw_exit, 'max_holding', close_ts)
            if position is not None:
                forced_reason = local_close_reason(close_ts)
                if forced_reason:
                    raw_exit = quote(bar, 'bid' if direction == 'LONG' else 'ask', 'close')
                    close_position(index, bar, raw_exit, forced_reason, close_ts)

        # Entries are evaluated at signal close and executed at the next bar open.
        signal = signals.get(index)
        if signal and position is None and index + 1 < len(bars):
            entry_bar = bars[index + 1]
            entry_ts = float(entry_bar['timestamp'])
            entry_close_ts = entry_ts + bar_seconds
            local_entry = datetime.fromtimestamp(entry_ts, timezone.utc).astimezone(tz)
            day_key = local_entry.date().isoformat()
            if local_close_reason(entry_close_ts) or local_entry.weekday() >= 5 and weekend_close:
                continue
            if daily_loss_limit_r is not None and daily_pnl.get(day_key, 0.0) <= -daily_loss_limit_r:
                blocked_loss += 1
                continue
            if max_trades_per_day is not None and daily_count.get(day_key, 0) >= max_trades_per_day:
                blocked_count += 1
                continue
            direction = str(signal.get('direction', '')).upper()
            if direction not in ('LONG', 'SHORT'):
                raise ValueError('signal direction must be LONG or SHORT')
            entry_side = 'ask' if direction == 'LONG' else 'bid'
            raw_entry = quote(entry_bar, entry_side, 'open')
            entry_price = raw_entry * (1.0 + slip_rate if direction == 'LONG' else 1.0 - slip_rate)
            stop_loss, take_profit = float(signal['stop_loss']), float(signal['take_profit'])
            risk = abs(raw_entry - stop_loss)
            if risk <= 0 or not math.isfinite(risk):
                continue
            if (direction == 'LONG' and not stop_loss < entry_price < take_profit) or (direction == 'SHORT' and not take_profit < entry_price < stop_loss):
                continue
            signal_max_bars = signal.get('max_holding_bars', max_bars)
            if signal_max_bars is not None and (not isinstance(signal_max_bars, int) or signal_max_bars < 1):
                raise ValueError('signal max_holding_bars must be a positive integer or None')
            effective_max_bars = min(max_bars, signal_max_bars) if signal_max_bars is not None else None
            partial_target = signal.get('partial_take_profit')
            partial_fraction = float(signal.get('partial_fraction', 0.5))
            if partial_target is not None:
                partial_target = float(partial_target)
                if not 0 < partial_fraction < 1:
                    raise ValueError('partial_fraction must be between zero and one')
                if ((direction == 'LONG' and not entry_price < partial_target < take_profit)
                        or (direction == 'SHORT' and not take_profit < partial_target < entry_price)):
                    raise ValueError('partial_take_profit must lie between entry and final take_profit')
            position = {'direction': direction, 'signal_index': index, 'entry_index': index + 1,
                        'entry_price': entry_price, 'stop_loss': stop_loss, 'take_profit': take_profit,
                        'max_holding_bars': effective_max_bars,
                        'risk': risk, 'risk_budget': equity * risk_per_trade_pct / 100.0,
                        'financing_cost': 0.0, 'rollover_count': 0,
                        'last_timestamp': entry_ts,
                        'partial_take_profit': partial_target,
                        'partial_fraction': partial_fraction,
                        'atr': float(signal.get('atr', 0.0) or 0.0),
                        'remaining_fraction': 1.0, 'partial_hit': False,
                        'move_stop_to_entry_after_partial': bool(signal.get('move_stop_to_entry_after_partial', False)),
                        'partial_gross_pnl': 0.0, 'partial_commission_cost': 0.0,
                        'partial_financing_cost': 0.0, 'partial_exits': []}
            daily_count[day_key] = daily_count.get(day_key, 0) + 1

    if position is not None and bars and close_at_end_of_data:
        last_index = len(bars) - 1
        last = bars[-1]
        side = 'bid' if position['direction'] == 'LONG' else 'ask'
        close_position(last_index, last, quote(last, side, 'close'), 'end_of_data',
                       float(last['timestamp']) + bar_seconds)

    returns = [trade['net_r'] for trade in trades]
    equity_r, peak, max_dd = 0.0, 0.0, 0.0
    for value in returns:
        equity_r += value
        peak = max(peak, equity_r)
        max_dd = max(max_dd, peak - equity_r)
    gross_wins = sum(max(0.0, t['net_r']) for t in trades)
    gross_losses = -sum(min(0.0, t['net_r']) for t in trades)
    return {
        'trades': trades, 'n_trades': len(trades),
        'open_position': dict(position) if position is not None else None,
        'total_r': sum(returns),
        'expectancy_r': sum(returns) / len(returns) if returns else 0.0,
        'profit_factor': gross_wins / gross_losses if gross_losses else (float('inf') if gross_wins else 0.0),
        'max_drawdown_r': max_dd, 'daily_pnl_r': daily_pnl,
        'equity_start': initial_equity, 'equity_end': equity,
        'net_pnl_account': equity - initial_equity, 'max_drawdown_pct': max_drawdown_pct,
        'equity_curve': equity_curve, 'risk_per_trade_pct': risk_per_trade_pct,
        'blocked_entries_daily_loss': blocked_loss,
        'blocked_entries_trade_limit': blocked_count,
        'costs_complete': costs_complete, 'cost_mode': cost_mode,
        'costs_applied': cost_mode != 'disabled',
        'cost_assumptions': {'commission_bps_per_side': commission_bps,
                             'slippage_bps_per_side': slippage_bps_per_side,
                             'slippage_note': ('all costs explicitly disabled; midpoint-only gross research' if cost_mode == 'disabled' else 'XTB snapshot does not publish slippage; None applies zero placeholder and marks costs incomplete.'),
                             'spread_source': cost_profile.get('spread_source', 'embedded in executable historical BID/ASK prices'),
                             'spread_is_broker_actual': spread_is_broker_actual,
                             'financing_source': cost_profile.get('financing_source', 'XTB Standard cost_assumptions.json'),
                             'rollover_timezone': 'UTC proxy at configured hour',
                             'currency_conversion_included': False},
    }
