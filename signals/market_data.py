"""Pure timestamp and OHLCV helpers used by signal lifecycle processing."""

import re
from datetime import datetime

import pytz


def as_utc_datetime(value):
    """Normalize supported datetime, epoch, and ISO-8601 inputs to UTC."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=pytz.utc)
    else:
        text = str(value).strip()
        try:
            return datetime.fromtimestamp(float(text), tz=pytz.utc)
        except ValueError:
            parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        return pytz.utc.localize(parsed)
    return parsed.astimezone(pytz.utc)


def ohlcv_bars(data):
    """Build aligned OHLCV bar dictionaries, skipping malformed rows."""
    timestamps = data.get('timestamps') or []
    fields = ('opens', 'highs', 'lows', 'prices')
    if not timestamps or any(not data.get(field) for field in fields):
        return []
    volume_values = data.get('volumes')
    aligned_lengths = [len(timestamps), *(len(data[field]) for field in fields)]
    if volume_values is not None:
        aligned_lengths.append(len(volume_values))
    count = min(aligned_lengths)
    bars = []
    for index in range(count):
        try:
            bar = {
                'timestamp': as_utc_datetime(timestamps[index]),
                'open': float(data['opens'][index]),
                'high': float(data['highs'][index]),
                'low': float(data['lows'][index]),
                'close': float(data['prices'][index]),
                'volume': None,
            }
            if volume_values is not None:
                try:
                    volume = float(volume_values[index])
                    if volume >= 0:
                        bar['volume'] = volume
                except (TypeError, ValueError, OverflowError):
                    pass
            bars.append(bar)
        except (TypeError, ValueError, OverflowError):
            continue
    return bars


def interval_duration_seconds(interval):
    """Return duration for the existing m/h/d candle interval notation."""
    match = re.fullmatch(r'(\d+)(m|h|d)', str(interval))
    if not match:
        raise ValueError(f"Nieobsługiwany interwał świecy: {interval}")
    amount = int(match.group(1))
    if amount <= 0:
        raise ValueError(f"Nieprawidłowy interwał świecy: {interval}")
    return amount * {'m': 60, 'h': 3600, 'd': 86400}[match.group(2)]
