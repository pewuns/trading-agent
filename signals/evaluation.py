"""Completed-candle selection for open signal evaluation."""

from datetime import timedelta


def completed_bars_since_signal(bars, signal_time, now, bar_minutes=15):
    """Return eligible (bar, close_time) pairs and the latest completed close."""
    duration = timedelta(minutes=bar_minutes)
    selected = [
        (bar, bar["timestamp"] + duration)
        for bar in bars
        if bar["timestamp"] >= signal_time
        and bar["timestamp"] + duration <= now
    ]
    current_price = selected[-1][0]["close"] if selected else None
    return selected, current_price
