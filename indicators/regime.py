"""Market-regime classification built on the shared ADX indicator."""

from .technical import calculate_adx


def detect_market_regime(highs, lows, closes, trend_threshold=25):
    """Return TREND, RANGE, or UNKNOWN together with the calculated ADX."""
    adx = calculate_adx(highs, lows, closes)
    if adx is None:
        return "UNKNOWN", None
    return ("TREND" if adx >= trend_threshold else "RANGE"), adx
