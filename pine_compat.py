"""Deterministic, conservative Pine-style bracket execution primitives.

The kernel deliberately models OHLC bars without inventing an intrabar path:
when the active stop and a profit target are both touched in one bar, the stop
is filled first. Costs are not applied here; callers must label resulting
returns as gross/cost-neutral until executable broker costs are available.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite


@dataclass(frozen=True)
class BracketPosition:
    direction: str
    entry: float
    stop: float
    target_1: float
    target_2: float
    remaining_fraction: float = 1.0
    partial_taken: bool = False

    def __post_init__(self):
        if self.direction not in ("LONG", "SHORT"):
            raise ValueError("direction must be LONG or SHORT")
        for name in ("entry", "stop", "target_1", "target_2"):
            value = float(getattr(self, name))
            if not isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if not isfinite(float(self.remaining_fraction)) or not 0 <= self.remaining_fraction <= 1:
            raise ValueError("remaining_fraction must be in [0, 1]")
        if self.direction == "LONG":
            valid = self.stop <= self.entry < self.target_1 <= self.target_2
        else:
            valid = self.stop >= self.entry > self.target_1 >= self.target_2
        if not valid:
            raise ValueError("bracket levels are inconsistent with direction")
        if self.partial_taken and self.remaining_fraction > 0 and self.stop != self.entry:
            raise ValueError("stop must be at entry after a partial take-profit")


def simulate_bracket_bar(
    position: BracketPosition, *, high: float, low: float,
) -> tuple[BracketPosition, list[dict]]:
    """Apply one completed OHLC bar and return updated position plus fills.

    The initial stop has priority over targets if both are touched in a bar.
    After TP1, half of the original position is closed and the stop moves to
    entry. TP2 closes all remaining quantity. If TP1 and the new break-even
    stop are both reachable in the same bar, the remaining quantity exits at
    break-even (conservative, deterministic ordering).
    """
    high, low = float(high), float(low)
    if not isfinite(high) or not isfinite(low) or high <= 0 or low <= 0 or low > high:
        raise ValueError("high and low must be finite positive prices with low <= high")
    if position.remaining_fraction == 0:
        return position, []

    long_side = position.direction == "LONG"
    stop_hit = low <= position.stop if long_side else high >= position.stop
    target_1_hit = high >= position.target_1 if long_side else low <= position.target_1
    target_2_hit = high >= position.target_2 if long_side else low <= position.target_2

    def closed(reason: str, price: float, fraction: float):
        fill = {"reason": reason, "price": float(price), "fraction": float(fraction)}
        updated = replace(position, remaining_fraction=0.0)
        return updated, [fill]

    # Ambiguous OHLC path: never award a target when the protective stop was
    # also reachable before the engine can know the actual tick sequence.
    if stop_hit:
        reason = "break_even" if position.partial_taken and position.stop == position.entry else "stop_loss"
        return closed(reason, position.stop, position.remaining_fraction)

    if position.partial_taken:
        if target_2_hit:
            return closed("final_take_profit", position.target_2, position.remaining_fraction)
        return position, []

    if not target_1_hit:
        return position, []

    partial_fraction = min(0.5, position.remaining_fraction)
    remaining = position.remaining_fraction - partial_fraction
    fill = {"reason": "partial_take_profit", "price": position.target_1,
            "fraction": partial_fraction}
    if remaining <= 1e-12:
        return replace(position, remaining_fraction=0.0, partial_taken=True), [fill]

    updated = replace(position, stop=position.entry,
                      remaining_fraction=remaining, partial_taken=True)
    if target_2_hit:
        return replace(updated, remaining_fraction=0.0), [
            fill,
            {"reason": "final_take_profit", "price": position.target_2,
             "fraction": remaining},
        ]
    be_hit = low <= position.entry if long_side else high >= position.entry
    if be_hit:
        return replace(updated, remaining_fraction=0.0), [
            fill,
            {"reason": "break_even", "price": position.entry,
             "fraction": remaining},
        ]
    return updated, [fill]


def pine_sma(values, length: int) -> list[float | None]:
    """Pine ta.sma semantics for a complete numeric series."""
    if not isinstance(length, int) or length < 1:
        raise ValueError("length must be a positive integer")
    result = [None] * len(values)
    for index in range(length - 1, len(values)):
        window = [float(value) for value in values[index - length + 1:index + 1]]
        if all(isfinite(value) for value in window):
            result[index] = sum(window) / length
    return result


def pine_sma_rsi(closes, length: int = 14) -> list[float | None]:
    """Reproduce the custom f_smaRsi() from the supplied Pine v5 scripts.

    This is intentionally NOT Wilder's RSI / ta.rsi: the source computes
    simple moving averages of positive and negative one-bar changes.
    """
    if not isinstance(length, int) or length < 1:
        raise ValueError("length must be a positive integer")
    prices = [float(value) for value in closes]
    if any(not isfinite(value) for value in prices):
        raise ValueError("closes must contain only finite numbers")
    changes = [None] + [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [None if value is None else max(value, 0.0) for value in changes]
    losses = [None if value is None else max(-value, 0.0) for value in changes]
    result = [None] * len(prices)
    for index in range(length, len(prices)):
        gain_window = gains[index - length + 1:index + 1]
        loss_window = losses[index - length + 1:index + 1]
        if any(value is None for value in gain_window + loss_window):
            continue
        avg_gain = sum(gain_window) / length
        avg_loss = sum(loss_window) / length
        if avg_gain == 0 and avg_loss == 0:
            result[index] = 50.0
        elif avg_loss == 0:
            result[index] = 100.0
        elif avg_gain == 0:
            result[index] = 0.0
        else:
            result[index] = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    return result


def pine_tf_trend_score(*, close: float, sma20: float | None,
                        sma50: float | None) -> float | None:
    """Three-vote trend score used by f_tfTrendScore() in Pine v5."""
    values = (float(close),)
    if not isfinite(values[0]):
        raise ValueError("close must be finite")
    if sma20 is None or sma50 is None:
        return None
    fast, slow = float(sma20), float(sma50)
    if not isfinite(fast) or not isfinite(slow):
        return None
    votes = (close > fast, close > slow, fast > slow)
    return sum(bool(vote) for vote in votes) / 3.0
