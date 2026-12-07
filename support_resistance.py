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
        match = next((zone for zone in clusters
                      if abs(price - (sum(zone["prices"]) / len(zone["prices"]))) <= tolerance), None)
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
    h = list(map(float, highs[start:end+1]))
    l = list(map(float, lows[start:end+1]))
    c = list(map(float, closes[start:end+1]))
    if len(c) < left_bars + right_bars + 2 or any(low > high for low, high in zip(l, h)):
        return result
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


def _atr_from_bars(bars, period=14):
    ranges = []
    for index, bar in enumerate(bars):
        high, low = float(bar["high"]), float(bar["low"])
        previous = float(bars[index - 1]["close"]) if index else float(bar["close"])
        ranges.append(max(high - low, abs(high - previous), abs(low - previous)))
    return sum(ranges[-period:]) / min(len(ranges), period) if ranges else 0.0


def analyze_mtf_support_resistance(frames, decision_at, current_price, *,
                                   lookback=160, proximity_atr=1.5):
    """Align S/R from 15m/1h/4h/1d bars using explicit completed-bar availability.

    decision_at and each bar's available_at are UTC epoch seconds. Bars without
    explicit availability, or available after the decision, are ignored.
    """
    result = {
        "alignment_score": 0.0, "alignment_label": "neutral",
        "available_timeframes": [], "timeframes": {},
    }
    try:
        decision = float(decision_at)
        price = float(current_price)
    except (TypeError, ValueError):
        return result
    if not isfinite(decision) or not isfinite(price):
        return result
    weights = {"15m": 1.0, "1h": 1.5, "4h": 2.0, "1d": 2.5}
    weighted_votes = []
    for name in ("15m", "1h", "4h", "1d"):
        eligible = []
        for bar in (frames or {}).get(name, []):
            try:
                available = float(bar["available_at"])
                values = [float(bar[key]) for key in ("high", "low", "close")]
                timestamp = float(bar["timestamp"])
                if (isfinite(available) and isfinite(timestamp) and available <= decision
                        and all(isfinite(value) for value in values) and values[1] <= values[0]):
                    eligible.append({**bar, "available_at": available, "timestamp": timestamp})
            except (KeyError, TypeError, ValueError):
                continue
        eligible.sort(key=lambda bar: (bar["available_at"], bar["timestamp"]))
        eligible = eligible[-max(lookback, 8):]
        frame_result = {
            "bars_used": len(eligible),
            "available_at": eligible[-1]["available_at"] if eligible else None,
            "support_distance_atr": None, "resistance_distance_atr": None,
            "alignment_vote": 0.0, "price_behavior": "insufficient_data",
        }
        if len(eligible) >= 8:
            highs = [float(bar["high"]) for bar in eligible]
            lows = [float(bar["low"]) for bar in eligible]
            closes = [float(bar["close"]) for bar in eligible]
            atr = _atr_from_bars(eligible)
            analysis = analyze_support_resistance(highs, lows, closes, atr, lookback=lookback)
            # Measure proximity from the current decision price, while the
            # zone geometry itself remains based only on completed OHLC bars.
            support_candidates = [zone for zone in analysis["support_zones"] if zone["price"] <= price]
            resistance_candidates = [zone for zone in analysis["resistance_zones"] if zone["price"] >= price]
            nearest_support = min(support_candidates, key=lambda zone: price - zone["price"], default=None)
            nearest_resistance = min(resistance_candidates, key=lambda zone: zone["price"] - price, default=None)
            support_distance = ((price - nearest_support["price"]) / atr) if nearest_support else None
            resistance_distance = ((nearest_resistance["price"] - price) / atr) if nearest_resistance else None
            support_distance = round(support_distance, 4) if support_distance is not None else None
            resistance_distance = round(resistance_distance, 4) if resistance_distance is not None else None
            vote = 0.0
            support_near = support_distance is not None and support_distance <= proximity_atr
            resistance_near = resistance_distance is not None and resistance_distance <= proximity_atr
            if support_near and resistance_near:
                vote = ((resistance_distance - support_distance)
                        / max(support_distance + resistance_distance, 1e-9))
            elif support_near:
                vote = 1.0
            elif resistance_near:
                vote = -1.0
            frame_result.update({
                "support": nearest_support,
                "resistance": nearest_resistance,
                "support_distance_atr": support_distance,
                "resistance_distance_atr": resistance_distance,
                "alignment_vote": max(-1.0, min(1.0, vote)),
                "price_behavior": analysis["price_behavior"],
                "atr": atr,
            })
            if nearest_support or nearest_resistance:
                weighted_votes.append((weights[name], frame_result["alignment_vote"]))
                result["available_timeframes"].append(name)
        result["timeframes"][name] = frame_result
    total_weight = sum(weight for weight, _ in weighted_votes)
    if total_weight:
        score = sum(weight * vote for weight, vote in weighted_votes) / total_weight
        result["alignment_score"] = round(max(-1.0, min(1.0, score)), 4)
        result["alignment_label"] = ("bullish" if score > 0.2 else
                                     "bearish" if score < -0.2 else "mixed")
    return result
