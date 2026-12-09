"""Legacy-compatible trend classification helpers."""


def determine_trend(ind):
    """Classify trend using the original three-condition scoring contract."""
    trend_count = 0
    if ind['price'] and ind['sma20'] and ind['price'] > ind['sma20']:
        trend_count += 1
    if ind['price'] and ind['sma50'] and ind['price'] > ind['sma50']:
        trend_count += 1
    if ind['sma20'] and ind['sma50'] and ind['sma20'] > ind['sma50']:
        trend_count += 1
    if trend_count >= 2:
        return 'UP'
    if trend_count == 0:
        return 'DOWN'
    return 'SIDEWAYS'
