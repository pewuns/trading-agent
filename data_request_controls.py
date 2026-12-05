"""Persistent per-market candle request cadence and cache helpers."""
from datetime import datetime, timezone

MAX_CACHE_AGE_SECONDS = {'15m': 30 * 60, '60m': 90 * 60, '1d': 30 * 60 * 60}


def interval_slot(interval, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('now must be timezone-aware')
    now = now.astimezone(timezone.utc)
    if interval == '15m':
        return now.strftime('%Y%m%d%H') + f'{(now.minute // 15) * 15:02d}'
    if interval in ('60m', '1h'):
        return now.strftime('%Y%m%d%H')
    if interval == '1d':
        return now.strftime('%Y%m%d')
    raise ValueError(f'Unsupported scheduled interval: {interval}')


def interval_cache_is_fresh(interval, age_seconds):
    return 0 <= age_seconds <= MAX_CACHE_AGE_SECONDS[interval]


def request_slot_due(interval, current_slot, previous_slot):
    """Return true only for the first attempt in a UTC cadence slot."""
    if interval not in MAX_CACHE_AGE_SECONDS:
        raise ValueError(f'Unsupported scheduled interval: {interval}')
    return current_slot != previous_slot
