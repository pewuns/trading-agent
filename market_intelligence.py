"""Deterministic scheduling, candidate scoring and audit helpers."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

WARSAW = ZoneInfo('Europe/Warsaw')
NEW_YORK = ZoneInfo('America/New_York')


def _local(value, zone=WARSAW):
    if value.tzinfo is None:
        return value.replace(tzinfo=zone)
    return value.astimezone(zone)


def is_market_open(info, now):
    """Conservative regular-session calendar; holidays are handled separately by data availability."""
    session = info.get('session', '24_7')
    market_type = info.get('type', '')
    local = _local(now)
    if session == '24_7' or market_type == 'crypto':
        return True
    if session == 'EU_US':
        # Spot FX: Sunday evening through Friday evening New York time.
        ny = _local(now, NEW_YORK)
        return (ny.weekday() == 6 and ny.time() >= time(17, 0)) or (0 <= ny.weekday() <= 3) or (ny.weekday() == 4 and ny.time() < time(17, 0))
    if session == 'FUTURES':
        ny = _local(now, NEW_YORK)
        if ny.weekday() == 5 or ny.weekday() == 6 and ny.time() < time(18, 0):
            return False
        if ny.weekday() == 4 and ny.time() >= time(17, 0):
            return False
        return not (time(17, 0) <= ny.time() < time(18, 0))
    if session == 'US' or market_type in ('stock', 'index') and session == 'US':
        ny = _local(now, NEW_YORK)
        return ny.weekday() < 5 and time(9, 30) <= ny.time() < time(16, 0)
    if session == 'EU':
        return local.weekday() < 5 and time(9, 0) <= local.time() < time(17, 30)
    return True


def should_run_hourly(now, last_run_hour=None):
    local = _local(now)
    hour_key = local.strftime('%Y-%m-%d %H')
    return local.minute < 30 and last_run_hour != hour_key


def should_run_morning_report(now):
    local = _local(now)
    return local.hour == 7 and 0 <= local.minute < 30


def score_trend_candidates(indicators):
    """Heuristic priority scores (0-100), explicitly NOT calibrated probabilities."""
    price = indicators.get('price')
    sma20 = indicators.get('sma20')
    sma50 = indicators.get('sma50')
    rsi = indicators.get('rsi', 50)
    if price is None or sma20 is None or sma50 is None:
        return {'reversal_score': 0, 'continuation_score': 0}
    reversal = 0
    continuation = 0
    if rsi <= 30 or rsi >= 70:
        reversal += 35
    elif rsi <= 38 or rsi >= 62:
        reversal += 20
    if (price - sma20) * (sma20 - sma50) < 0:
        reversal += 30
    if abs(price - sma20) / max(abs(sma20), 1e-12) > 0.008:
        reversal += 15
    if (price > sma20 > sma50) or (price < sma20 < sma50):
        continuation += 45
    if (rsi >= 55 and price > sma20 > sma50) or (rsi <= 45 and price < sma20 < sma50):
        continuation += 30
    if abs(price - sma20) / max(abs(sma20), 1e-12) > 0.003:
        continuation += 15
    return {'reversal_score': min(100, reversal), 'continuation_score': min(100, continuation)}


def should_send_alert(state, market, alert_type, now, cooldown_hours=4):
    key = f'{market}:{alert_type}'
    previous = state.get(key)
    if not previous:
        return True
    try:
        last = datetime.fromisoformat(previous)
        if last.tzinfo is None:
            last = last.replace(tzinfo=now.tzinfo)
        return now - last >= timedelta(hours=cooldown_hours)
    except (TypeError, ValueError):
        return True
