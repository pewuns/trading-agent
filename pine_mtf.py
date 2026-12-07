"""Causal multi-timeframe alignment for completed higher-timeframe bars.

The caller supplies each higher-timeframe bar's availability timestamp
(the close time, not its opening time). A value becomes visible to a base
bar only when availability_timestamp <= base_timestamp. No forward fill from
an unfinished higher-timeframe candle is possible.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime


def _is_aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


def _validate_timestamps(values, name: str, *, strictly_increasing: bool):
    timestamps = list(values)
    if any(not isinstance(value, datetime) for value in timestamps):
        raise ValueError(f"{name} must contain datetime values")
    awareness = {_is_aware(value) for value in timestamps}
    if len(awareness) > 1:
        raise ValueError(f"{name} cannot mix timezone-aware and naive timestamps")
    for previous, current in zip(timestamps, timestamps[1:]):
        if current < previous or (strictly_increasing and current == previous):
            qualifier = "strictly increasing" if strictly_increasing else "sorted"
            raise ValueError(f"{name} must be {qualifier}")
    return timestamps, awareness.pop() if awareness else None


def align_completed_timeframe(
    base_timestamps,
    higher_timeframe_available_at,
    higher_timeframe_values,
):
    """Align the latest completed HTF value to each base timestamp.

    higher_timeframe_available_at[i] must identify when the corresponding
    HTF value became knowable (normally the HTF candle close). Equality is
    allowed: a bar closing at 10:00 is available to a base decision timestamp
    of 10:00, but not to 09:59.
    """
    base, base_aware = _validate_timestamps(
        base_timestamps, "base_timestamps", strictly_increasing=False
    )
    available, available_aware = _validate_timestamps(
        higher_timeframe_available_at, "higher_timeframe_available_at",
        strictly_increasing=True,
    )
    values = list(higher_timeframe_values)
    if len(available) != len(values):
        raise ValueError("higher timeframe timestamps and values must have equal lengths")
    if bool(base) and bool(available) and base_aware != available_aware:
        raise ValueError("base and higher timeframe timestamps must both be naive or both timezone-aware")

    result = []
    for timestamp in base:
        index = bisect_right(available, timestamp) - 1
        result.append(values[index] if index >= 0 else None)
    return result
