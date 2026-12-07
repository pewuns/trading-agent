"""Independent per-instrument portfolio risk overlay for simulated research.

Every signal is simulated independently, then hypothetical trades are sorted
chronologically and gated through one shared budget across strategy books for
that instrument. Daily loss is realized-only; no broker or live order path exists.
"""
from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from zoneinfo import ZoneInfo


def apply_simulated_risk_layer(
    trades, bars, *, open_positions=(), risk_per_trade_pct=1.0,
    max_daily_loss_pct=3.0, max_concurrent_positions=2,
    max_open_risk_pct=2.0, max_trades_per_day=3,
    strategy_max_trades_per_day=None,
    session_timezone='Europe/Warsaw', bar_seconds=3600,
):
    """Filter simulated trades using one shared portfolio risk budget.

    Closed trade PnL is realized at the exit bar close. Entry events use the
    entry bar open, so a position exiting before a later bar entry releases
    exposure first. Daily kill-switch PnL is grouped by local session date.
    """
    risk_per_trade_pct = float(risk_per_trade_pct)
    max_daily_loss_pct = float(max_daily_loss_pct)
    max_open_risk_pct = float(max_open_risk_pct)
    if not isfinite(risk_per_trade_pct) or not 0 < risk_per_trade_pct <= 100:
        raise ValueError('risk_per_trade_pct must be in (0, 100]')
    if not isfinite(max_daily_loss_pct) or not 0 < max_daily_loss_pct <= 100:
        raise ValueError('max_daily_loss_pct must be in (0, 100]')
    if not isinstance(max_concurrent_positions, int) or max_concurrent_positions < 1:
        raise ValueError('max_concurrent_positions must be a positive integer')
    if not isfinite(max_open_risk_pct) or max_open_risk_pct < risk_per_trade_pct:
        raise ValueError('max_open_risk_pct must be at least risk_per_trade_pct')
    if not isinstance(max_trades_per_day, int) or max_trades_per_day < 1:
        raise ValueError('max_trades_per_day must be a positive integer')
    if strategy_max_trades_per_day is not None:
        if not isinstance(strategy_max_trades_per_day, dict):
            raise TypeError('strategy_max_trades_per_day must be a mapping')
        if any(not isinstance(value, int) or value < 1
               for value in strategy_max_trades_per_day.values()):
            raise ValueError('strategy-specific daily trade limits must be positive integers')
    if not isinstance(bar_seconds, int) or bar_seconds <= 0:
        raise ValueError('bar_seconds must be a positive integer')
    tz = ZoneInfo(session_timezone)
    bars = list(bars)
    trades = list(trades)
    open_positions = list(open_positions)
    if not bars:
        raise ValueError('bars cannot be empty')

    def timestamp(index, *, close=False):
        if not isinstance(index, int) or index < 0 or index >= len(bars):
            raise ValueError('trade index is outside the supplied bars')
        value = float(bars[index]['timestamp']) + (bar_seconds if close else 0)
        if not isfinite(value):
            raise ValueError('bar timestamps must be finite')
        return value

    events = []
    for ordinal, original in enumerate(trades):
        row = dict(original)
        entry_index, exit_index = int(row['entry_index']), int(row['exit_index'])
        net_r = float(row['net_r'])
        if not isfinite(net_r):
            raise ValueError('trade net_r must be finite')
        if exit_index < entry_index:
            raise ValueError('trade exit_index cannot precede entry_index')
        identity = f"{row.get('strategy_id', 'strategy')}:{ordinal}:{entry_index}:{exit_index}"
        events.append((timestamp(entry_index), 1, identity, 'entry', row))
        events.append((timestamp(exit_index, close=True), 0, identity, 'exit', row))

    for ordinal, original in enumerate(open_positions):
        row = dict(original)
        entry_index = int(row['entry_index'])
        identity = f"{row.get('strategy_id', 'strategy')}:open:{ordinal}:{entry_index}"
        events.append((timestamp(entry_index), 1, identity, 'open_entry', row))

    events.sort(key=lambda item: (item[0], item[1], item[2]))
    active = {}
    accepted_ids = set()
    accepted_trades, blocked_trades = [], []
    accepted_open_positions, blocked_open_positions = [], []
    daily_entries, strategy_daily_entries, daily_pnl, day_start_equity = {}, {}, {}, {}
    kill_switch_days = set()
    equity = 1000.0
    max_open_risk = 0.0
    max_concurrent = 0

    def day_for(epoch):
        return datetime.fromtimestamp(epoch, timezone.utc).astimezone(tz).date().isoformat()

    for epoch, _, identity, event_type, row in events:
        day = day_for(epoch)
        day_start_equity.setdefault(day, equity)
        if event_type == 'exit':
            if identity not in accepted_ids:
                continue
            active.pop(identity, None)
            account_pnl = equity * risk_per_trade_pct / 100.0 * float(row['net_r'])
            equity += account_pnl
            daily_pnl[day] = daily_pnl.get(day, 0.0) + account_pnl
            row['risk_layer_account_pnl'] = account_pnl
            row['risk_layer_equity_after'] = equity
            row['risk_layer_status'] = 'ACCEPTED'
            if daily_pnl[day] / day_start_equity[day] <= -max_daily_loss_pct / 100.0:
                kill_switch_days.add(day)
            continue

        is_open_snapshot = event_type == 'open_entry'
        reason = None
        if day in kill_switch_days:
            reason = 'daily_loss_kill_switch'
        elif daily_entries.get(day, 0) >= max_trades_per_day:
            reason = 'max_trades_per_day'
        elif strategy_daily_entries.get((str(row.get('strategy_id', 'strategy')), day), 0) >= int((strategy_max_trades_per_day or {}).get(str(row.get('strategy_id', 'strategy')), max_trades_per_day)):
            reason = 'strategy_max_trades_per_day'
        elif any(item['strategy_id'] == str(row.get('strategy_id', 'strategy'))
                 for item in active.values()):
            reason = 'strategy_position_already_open'
        elif len(active) >= max_concurrent_positions:
            reason = 'max_concurrent_positions'
        elif sum(item['risk_pct'] for item in active.values()) + risk_per_trade_pct > max_open_risk_pct + 1e-12:
            reason = 'max_open_risk_exceeded'

        if reason:
            row['risk_layer_status'] = 'BLOCKED'
            row['risk_block_reason'] = reason
            (blocked_open_positions if is_open_snapshot else blocked_trades).append(row)
            continue

        daily_entries[day] = daily_entries.get(day, 0) + 1
        strategy_key = (str(row.get('strategy_id', 'strategy')), day)
        strategy_daily_entries[strategy_key] = strategy_daily_entries.get(strategy_key, 0) + 1
        active[identity] = {'risk_pct': risk_per_trade_pct, 'row': row,
                            'strategy_id': str(row.get('strategy_id', 'strategy'))}
        max_open_risk = max(max_open_risk,
                            sum(item['risk_pct'] for item in active.values()))
        max_concurrent = max(max_concurrent, len(active))
        row['risk_layer_status'] = 'ACCEPTED'
        row['risk_per_trade_pct'] = risk_per_trade_pct
        if is_open_snapshot:
            accepted_open_positions.append(row)
        else:
            accepted_ids.add(identity)
            accepted_trades.append(row)

    return {
        'accepted_trades': accepted_trades,
        'blocked_trades': blocked_trades,
        'accepted_open_positions': accepted_open_positions,
        'blocked_open_positions': blocked_open_positions,
        'risk_per_trade_pct': risk_per_trade_pct,
        'max_daily_loss_pct': max_daily_loss_pct,
        'max_concurrent_positions': max_concurrent_positions,
        'max_open_risk_pct': max_open_risk_pct,
        'max_trades_per_day': max_trades_per_day,
        'strategy_max_trades_per_day': dict(strategy_max_trades_per_day or {}),
        'daily_realized_pnl': daily_pnl,
        'daily_entry_counts': daily_entries,
        'strategy_daily_entry_counts': {f'{strategy}|{day}': count
                                        for (strategy, day), count in strategy_daily_entries.items()},
        'kill_switch_days': sorted(kill_switch_days),
        'max_observed_open_risk_pct': max_open_risk,
        'max_observed_concurrent_positions': max_concurrent,
        'open_risk_pct': sum(item['risk_pct'] for item in active.values()),
        'open_position_count': len(active),
        'equity_start': 1000.0,
        'equity_end': equity,
        'execution_enabled': False,
    }
