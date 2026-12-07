"""Deterministic entry and support/resistance gates for the live signal engine."""
from __future__ import annotations

from math import isfinite


def classify_support_resistance_reaction(indicators, max_distance_atr=1.0):
    """Return LONG/SHORT only for a nearby, confirmed S/R reaction or retest."""
    if not isinstance(indicators, dict):
        return None
    behavior = indicators.get('price_behavior')
    support_distance = indicators.get('support_distance_atr')
    resistance_distance = indicators.get('resistance_distance_atr')
    if behavior in ('rejection_support', 'retest_support'):
        if isinstance(support_distance, (int, float)) and not isinstance(support_distance, bool) and isfinite(support_distance) and 0 <= support_distance <= max_distance_atr:
            return 'LONG'
    if behavior in ('rejection_resistance', 'retest_resistance'):
        if isinstance(resistance_distance, (int, float)) and not isinstance(resistance_distance, bool) and isfinite(resistance_distance) and 0 <= resistance_distance <= max_distance_atr:
            return 'SHORT'
    return None


def validate_pullback_entry(direction, price, sma20, atr, rsi, opens, closes,
                            max_extension_atr=1.5, long_rsi_max=70.0,
                            short_rsi_min=30.0):
    """Require proximity to SMA20 and a two-candle pullback/reversal trigger.

    For LONG, the previous completed candle must be bearish and the latest
    completed candle bullish with a higher close. SHORT is the inverse.
    Arrays must contain completed candles only.
    """
    try:
        price, sma20, atr, rsi = map(float, (price, sma20, atr, rsi))
        if not all(isfinite(value) for value in (price, sma20, atr, rsi, max_extension_atr)):
            return False
        if atr <= 0 or max_extension_atr <= 0 or abs(price - sma20) / atr > max_extension_atr:
            return False
        if len(opens) < 2 or len(closes) < 2:
            return False
        previous_open, latest_open = float(opens[-2]), float(opens[-1])
        previous_close, latest_close = float(closes[-2]), float(closes[-1])
        if not all(isfinite(value) for value in (previous_open, latest_open, previous_close, latest_close)):
            return False
    except (TypeError, ValueError, IndexError):
        return False

    if direction == 'LONG':
        return (rsi < long_rsi_max and previous_close < previous_open
                and latest_close > latest_open and latest_close > previous_close
                and latest_close == price)
    if direction == 'SHORT':
        return (rsi > short_rsi_min and previous_close > previous_open
                and latest_close < latest_open and latest_close < previous_close
                and latest_close == price)
    return False
