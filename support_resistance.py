"""Point-in-time support/resistance zones derived from confirmed OHLC pivots."""
from __future__ import annotations

from math import isfinite


def _empty_result():
    return {
        "support_zones": [], "resistance_zones": [],
        "nearest_support": None, "nearest_resistance": None,
        "nearest_support_distance_atr": None,
        "nearest_resistance_distance_atr": None,
        "price_behavior": "insufficient_data",
    }


def _finite_series(values):
    try:
        return all(isfinite(float(value)) for value in values)
    except (TypeError, ValueError):
        return False


def _pivot_points(values, left_bars, right_bars, kind):
    points = []
    # A pivot is only observable after all right-hand confirmation bars exist.
    for index in range(left_bars, len(values) - right_bars):
        window = values[index-left_bars:index+right_bars+1]
        value = values[index]
        if kind == "high" and value == max(window) and window.count(value) == 1:
            points.append((index, float(value)))
        elif kind == "low" and value == min(window) and window.count(value) == 1:
            points.append((index, float(value)))
    return points


def _cluster(points, tolerance, total_bars):
    clusters = []
    for index, price in sorted(points, key=lambda item: item[1]):
        match = next((zone for zone in clusters if abs(price - (sum(zone["prices"]) / len(zone["prices"]))) <= tolerance), None)
        if match is None:
            clusters.append({"prices": [price], "indices": [index]})
        else:
            match["prices"].append(price)
            match["indices"].append(index)
    zones = []
    for cluster in clusters:
        touch_count = len(cluster["prices"])
        age = max(0, total_bars - 1 - max(cluster["indices"]))
        recency = max(0.0, 1.0 - age / max(total_bars, 1))
        strength = min(100.0, 25.0 * touch_count + 25.0 * recency)
        zones.append({
            "price": sum(cluster["prices"]) / touch_count,
            "touch_count": touch_count,
            "strength": round(strength, 2),
            "last_touch_index": max(cluster["indices"]),
            "age_bars": age,
        })
    return sorted(zones, key=lambda zone: (-zone["strength"], zone["price"]))


def analyze_support_resistance(highs, lows, closes, atr, *, lookback=160,
                                left_bars=3, right_bars=3, as_of_index=None):
    """Return zones known at the requested bar; no pivot uses unconfirmed future bars."""
    result = _empty_result()
    if not (len(highs) == len(lows) == len(closes)) or not closes:
        return result
    if not all(_finite_series(series) for series in (highs, lows, closes)):
        return result
    try:
        atr = float(atr)
        left_bars, right_bars = int(left_bars), int(right_bars)
    except (TypeError, ValueError):
        return result
    if not isfinite(atr) or atr <= 0 or left_bars < 1 or right_bars < 1:
        return result
    end = len(closes) - 1 if as_of_index is None else min(int(as_of_index), len(closes) - 1)
    if end < 0:
        return result
    start = max(0, end - max(lookback, left_bars + right_bars + 1) + 1)
    h, l, c = list(map(float, highs[start:end+1])), list(map(float, lows[start:end+1])), list(map(float, closes[start:end+1]))
    if len(c) < left_bars + right_bars + 2:
        return result
    if any(low > high for low, high in zip(l, h)):
        return result
    # The final right_bars candles are deliberately excluded as pivot candidates.
    resistance_points = _pivot_points(h, left_bars, right_bars, "high")
    support_points = _pivot_points(l, left_bars, right_bars, "low")
    tolerance = max(atr * 0.35, 1e-12)
    support_zones = _cluster(support_points, tolerance, len(c))
    resistance_zones = _cluster(resistance_points, tolerance, len(c))
    current = c[-1]
    supports = [zone for zone in support_zones if zone["price"] <= current]
    resistances = [zone for zone in resistance_zones if zone["price"] >= current]
    nearest_support = min(supports, key=lambda zone: current - zone["price"], default=None)
    nearest_resistance = min(resistances, key=lambda zone: zone["price"] - current, default=None)
    support_distance = (current - nearest_support["price"]) / atr if nearest_support else None
    resistance_distance = (nearest_resistance["price"] - current) / atr if nearest_resistance else None

    behavior = "between_zones"
    prior = c[-2] if len(c) > 1 else current
    crossed_resistance = any(prior <= zone["price"] and current > zone["price"] + tolerance
                             for zone in resistance_zones)
    crossed_support = any(prior >= zone["price"] and current < zone["price"] - tolerance
                          for zone in support_zones)
    if crossed_resistance:
        behavior = "breakout_up"
    elif crossed_support:
        behavior = "breakout_down"
    elif nearest_resistance and h[-1] >= nearest_resistance["price"] - tolerance and current < nearest_resistance["price"]:
        behavior = "rejection_resistance"
    elif nearest_support and l[-1] <= nearest_support["price"] + tolerance and current > nearest_support["price"]:
        behavior = "rejection_support"
    elif nearest_resistance and prior > nearest_resistance["price"] and current <= nearest_resistance["price"] + tolerance:
        behavior = "retest_resistance"
    elif nearest_support and prior < nearest_support["price"] and current >= nearest_support["price"] - tolerance:
        behavior = "retest_support"

    result.update({
        "support_zones": support_zones,
        "resistance_zones": resistance_zones,
        "nearest_support": nearest_support,
        "nearest_resistance": nearest_resistance,
        "nearest_support_distance_atr": round(support_distance, 4) if support_distance is not None else None,
        "nearest_resistance_distance_atr": round(resistance_distance, 4) if resistance_distance is not None else None,
        "price_behavior": behavior,
    })
    return result
