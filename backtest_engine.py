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
