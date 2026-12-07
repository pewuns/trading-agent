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
        # FX: Sunday open through Friday close, with a conservative daily
        # rollover block before/through the 17:00-18:00 New York pause.
        ny = _local(now, NEW_YORK)
        if ny.weekday() == 6:
            return ny.time() >= time(17, 0)
        if ny.weekday() == 4:
            return ny.time() < time(16, 50)
        if 0 <= ny.weekday() <= 3:
            return not (time(16, 50) <= ny.time() < time(18, 0))
        return False
    if session == 'FUTURES':
        ny = _local(now, NEW_YORK)
        if ny.weekday() == 5 or ny.weekday() == 6 and ny.time() < time(18, 0):
            return False
        if ny.weekday() == 4 and ny.time() >= time(16, 50):
            return False
        return not (time(16, 50) <= ny.time() < time(18, 0))
    if session == 'US' or market_type in ('stock', 'index') and session == 'US':
        ny = _local(now, NEW_YORK)
        return ny.weekday() < 5 and time(9, 30) <= ny.time() < time(15, 50)
    if session == 'EU':
        return local.weekday() < 5 and time(9, 0) <= local.time() < time(17, 20)
    return True




def warsaw_day_bounds(now):
    """Return Warsaw calendar-day and week starts as UTC-aware datetimes."""
    local = _local(now, WARSAW)
    day = datetime.combine(local.date(), time.min, tzinfo=WARSAW)
    week = datetime.combine((local - timedelta(days=local.weekday())).date(), time.min, tzinfo=WARSAW)
    return day.astimezone(ZoneInfo('UTC')), week.astimezone(ZoneInfo('UTC'))


def should_force_session_exit(info, now, buffer_minutes=10):
    """Whether a tracked non-crypto position must be flattened before close.

    The bot tracks analytical/paper signals; this is a simulated time exit,
    not a broker order. Crypto remains 24/7 and is not force-closed by session.
    """
    session = info.get('session', '24_7')
    market_type = info.get('type', '')
    if session == '24_7' or market_type == 'crypto':
        return False

    local = _local(now)
    ny = _local(now, NEW_YORK)
    if session == 'EU':
        if local.weekday() >= 5:
            return True
        cutoff = time(17, 30)
        return local.time() >= (datetime.combine(local.date(), cutoff) - timedelta(minutes=buffer_minutes)).time()
    if session == 'US':
        if ny.weekday() >= 5:
            return True
        cutoff = time(16, 0)
        return ny.time() >= (datetime.combine(ny.date(), cutoff) - timedelta(minutes=buffer_minutes)).time()
    if session == 'EU_US':
        if ny.weekday() == 5:
            return True
        if ny.weekday() == 6:
            return ny.time() < time(17, 0)
        cutoff = time(17, 0)
        return ny.time() >= (datetime.combine(ny.date(), cutoff) - timedelta(minutes=buffer_minutes)).time()
    if session == 'FUTURES':
        if ny.weekday() == 5:
            return True
        if ny.weekday() == 6:
            return ny.time() < time(18, 0)
        cutoff = time(17, 0)
        return ny.time() >= (datetime.combine(ny.date(), cutoff) - timedelta(minutes=buffer_minutes)).time()
    return False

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
    ema20 = indicators.get('ema20') or indicators.get('sma20')
    ema50 = indicators.get('ema50') or indicators.get('sma50')
    ema200 = indicators.get('ema200')
    rsi = indicators.get('rsi', 50)
    macd = indicators.get('macd_histogram')
    if price is None or ema20 is None or ema50 is None:
        return {'reversal_score': 0, 'continuation_score': 0}

    trend_up = price > ema20 > ema50 and (ema200 is None or ema50 > ema200)
    trend_down = price < ema20 < ema50 and (ema200 is None or ema50 < ema200)
    reversal = 0
    continuation = 0
    if rsi <= 30 or rsi >= 70:
        reversal += 35
    elif rsi <= 38 or rsi >= 62:
        reversal += 20
    if (price - ema20) * (ema20 - ema50) < 0:
        reversal += 30
    if abs(price - ema20) / max(abs(ema20), 1e-12) > 0.008:
        reversal += 15
    if macd is not None and (trend_up and macd < 0 or trend_down and macd > 0):
        reversal += 15

    if trend_up or trend_down:
        continuation += 45
    if (trend_up and rsi >= 55) or (trend_down and rsi <= 45):
        continuation += 25
    if macd is not None and (trend_up and macd > 0 or trend_down and macd < 0):
        continuation += 20
    if abs(price - ema20) / max(abs(ema20), 1e-12) > 0.003:
        continuation += 10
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