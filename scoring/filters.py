"""Pure market-level scoring filters.

These functions intentionally preserve the legacy thresholds and edge cases.
They do not estimate execution quality or apply transaction costs.
"""


def check_extreme_volatility(atr_percent, market_type):
    """Return whether ATR percentage is within the existing market limit."""
    volatility_limits = {
        'forex': 1.5,
        'index': 3.0,
        'commodity': 5.0,
        'crypto': 8.0,
        'stock': 5.0,
    }
    return atr_percent <= volatility_limits.get(market_type, 3.0)


def check_liquidity(volume, market_type):
    """Preserve the legacy volume thresholds and zero-volume exception.

    A zero volume means the data source does not report this metric for the
    instrument; it is not treated as evidence of illiquidity. Execution
    quality still requires independent bid/ask observations.
    """
    if volume == 0:
        return True
    min_volume = {
        'forex': 1000000,
        'index': 100000,
        'commodity': 1000,
        'crypto': 100,
        'stock': 200000,
    }
    return volume >= min_volume.get(market_type, 100000)
