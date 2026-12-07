"""Standalone Pine-style indicator primitives for research replication.

This module is deliberately independent of the existing strategy modules.
It implements common Pine series calculations only; strategy parameters,
signals, filters and trade rules are not defined or modified here.
"""
from __future__ import annotations

from math import isfinite, sqrt


def _length(length: int) -> None:
    if not isinstance(length, int) or isinstance(length, bool) or length < 1:
        raise ValueError("length must be a positive integer")


def _series(values, name: str) -> list[float | None]:
    result = []
    for value in values:
        if value is None:
            result.append(None)
            continue
        number = float(value)
        if not isfinite(number):
            raise ValueError(f"{name} must contain only finite numbers or None")
        result.append(number)
    return result


def pine_sma(values, length: int) -> list[float | None]:
    """ta.sma-style rolling arithmetic mean; requires a full valid window."""
    _length(length)
    data = _series(values, "values")
    out = [None] * len(data)
    for i in range(length - 1, len(data)):
        window = data[i - length + 1:i + 1]
        if all(value is not None for value in window):
            out[i] = sum(window) / length
    return out


def pine_ema(values, length: int) -> list[float | None]:
    """ta.ema-style recursive EMA, seeded by the first non-NA observation."""
    _length(length)
    data = _series(values, "values")
    alpha = 2.0 / (length + 1.0)
    out = [None] * len(data)
    previous = None
    for i, value in enumerate(data):
        if value is None:
            continue
        previous = value if previous is None else alpha * value + (1.0 - alpha) * previous
        out[i] = previous
    return out


def pine_rma(values, length: int) -> list[float | None]:
    """ta.rma-style Wilder smoothing, seeded by the first full SMA window."""
    _length(length)
    data = _series(values, "values")
    out = [None] * len(data)
    seed_values = []
    previous = None
    for i, value in enumerate(data):
        if value is None:
            continue
        if previous is None:
            seed_values.append(value)
            if len(seed_values) == length:
                previous = sum(seed_values) / length
                out[i] = previous
        else:
            previous = (previous * (length - 1) + value) / length
            out[i] = previous
    return out


def pine_true_range(*, high, low, close) -> list[float | None]:
    """ta.tr(true) semantics: high-low on the first bar, gap-aware thereafter."""
    highs, lows, closes = (_series(high, "high"), _series(low, "low"),
                           _series(close, "close"))
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("high, low and close must have equal lengths")
    out = []
    previous_close = None
    for h, l, c in zip(highs, lows, closes):
        if h is None or l is None or c is None:
            out.append(None)
            previous_close = c
            continue
        if h < l:
            raise ValueError("high must be greater than or equal to low")
        if previous_close is None:
            out.append(h - l)
        else:
            out.append(max(h - l, abs(h - previous_close), abs(l - previous_close)))
        previous_close = c
    return out


def pine_atr(*, high, low, close, length: int = 14) -> list[float | None]:
    """ta.atr-style Wilder RMA of gap-aware true range."""
    _length(length)
    return pine_rma(pine_true_range(high=high, low=low, close=close), length)


def pine_bollinger_bands(values, length: int = 20, multiplier: float = 2.0):
    """Return (basis, upper, lower), using population standard deviation."""
    _length(length)
    multiplier = float(multiplier)
    if not isfinite(multiplier) or multiplier < 0:
        raise ValueError("multiplier must be finite and non-negative")
    data = _series(values, "values")
    basis = pine_sma(data, length)
    upper, lower = [None] * len(data), [None] * len(data)
    for i in range(length - 1, len(data)):
        window = data[i - length + 1:i + 1]
        if any(value is None for value in window):
            continue
        mean = basis[i]
        variance = sum((value - mean) ** 2 for value in window) / length
        deviation = sqrt(variance)
        upper[i] = mean + multiplier * deviation
        lower[i] = mean - multiplier * deviation
    return basis, upper, lower


def pine_stochastic(*, high, low, close, length: int = 14) -> list[float | None]:
    """ta.stoch(close, high, low, length): raw %K on a rolling range."""
    _length(length)
    highs, lows, closes = (_series(high, "high"), _series(low, "low"),
                           _series(close, "close"))
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("high, low and close must have equal lengths")
    out = [None] * len(closes)
    for i in range(length - 1, len(closes)):
        hs, ls, c = highs[i - length + 1:i + 1], lows[i - length + 1:i + 1], closes[i]
        if c is None or any(value is None for value in hs + ls):
            continue
        highest, lowest = max(hs), min(ls)
        out[i] = 50.0 if highest == lowest else 100.0 * (c - lowest) / (highest - lowest)
    return out


def pine_rsi(values, length: int = 14) -> list[float | None]:
    """ta.rsi-style RSI using Wilder RMA of positive and negative changes."""
    _length(length)
    data = _series(values, "values")
    changes = [None] + [
        None if data[i] is None or data[i - 1] is None else data[i] - data[i - 1]
        for i in range(1, len(data))
    ]
    gains = [None if value is None else max(value, 0.0) for value in changes]
    losses = [None if value is None else max(-value, 0.0) for value in changes]
    avg_gain, avg_loss = pine_rma(gains, length), pine_rma(losses, length)
    result = [None] * len(data)
    for i, (gain, loss) in enumerate(zip(avg_gain, avg_loss)):
        if gain is None or loss is None:
            continue
        if gain == 0 and loss == 0:
            result[i] = 50.0
        elif loss == 0:
            result[i] = 100.0
        elif gain == 0:
            result[i] = 0.0
        else:
            result[i] = 100.0 - 100.0 / (1.0 + gain / loss)
    return result


def pine_dmi_adx(*, high, low, close, di_length: int = 14,
                 adx_smoothing: int = 14):
    """Return (+DI, -DI, ADX) using Wilder RMA smoothing.

    This mirrors the standard ta.dmi(diLength, adxSmoothing) construction.
    The first directional-movement observation is zero because no prior bar
    exists; ADX becomes available only after enough valid DX observations.
    """
    _length(di_length)
    _length(adx_smoothing)
    highs, lows, closes = (_series(high, "high"), _series(low, "low"),
                           _series(close, "close"))
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("high, low and close must have equal lengths")
    plus_dm, minus_dm = [], []
    for i, (h, l) in enumerate(zip(highs, lows)):
        if h is None or l is None:
            plus_dm.append(None)
            minus_dm.append(None)
            continue
        if h < l:
            raise ValueError("high must be greater than or equal to low")
        if i == 0 or highs[i - 1] is None or lows[i - 1] is None:
            plus_dm.append(0.0)
            minus_dm.append(0.0)
            continue
        up_move = h - highs[i - 1]
        down_move = lows[i - 1] - l
        plus_dm.append(up_move if up_move > down_move and up_move > 0 else 0.0)
        minus_dm.append(down_move if down_move > up_move and down_move > 0 else 0.0)

    smoothed_plus = pine_rma(plus_dm, di_length)
    smoothed_minus = pine_rma(minus_dm, di_length)
    smoothed_tr = pine_rma(pine_true_range(high=highs, low=lows, close=closes), di_length)
    plus_di, minus_di, dx = [], [], []
    for plus, minus, tr in zip(smoothed_plus, smoothed_minus, smoothed_tr):
        if plus is None or minus is None or tr is None:
            plus_di.append(None)
            minus_di.append(None)
            dx.append(None)
            continue
        pdi = 0.0 if tr == 0 else 100.0 * plus / tr
        mdi = 0.0 if tr == 0 else 100.0 * minus / tr
        denominator = pdi + mdi
        plus_di.append(pdi)
        minus_di.append(mdi)
        dx.append(0.0 if denominator == 0 else 100.0 * abs(pdi - mdi) / denominator)
    return plus_di, minus_di, pine_rma(dx, adx_smoothing)
