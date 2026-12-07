"""Build causal hourly snapshots from executable BID/ASK history.

Higher timeframes are reconstructed only from complete 4h/1d buckets. The
Dukascopy export has no volume field, so volume-derived live features remain
unavailable rather than being fabricated.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import math

from strategies.interface import MarketSnapshot


HOUR_SECONDS = 3600


def _ema(values, period):
    result = [None] * len(values)
    if len(values) < period:
        return result
    current = sum(values[:period]) / period
    result[period - 1] = current
    alpha = 2.0 / (period + 1.0)
    for index in range(period, len(values)):
        current += alpha * (values[index] - current)
        result[index] = current
    return result


def _sma(values, period):
    result = [None] * len(values)
    rolling = 0.0
    for index, value in enumerate(values):
        rolling += value
        if index >= period:
            rolling -= values[index - period]
        if index >= period - 1:
            result[index] = rolling / period
    return result


def _wilder(values, period):
    result = [None] * len(values)
    if len(values) < period:
        return result
    current = sum(values[:period]) / period
    result[period - 1] = current
    for index in range(period, len(values)):
        current = (current * (period - 1) + values[index]) / period
        result[index] = current
    return result


def _rsi(closes, period=14):
    gains, losses = [0.0], [0.0]
    for index in range(1, len(closes)):
        change = closes[index] - closes[index - 1]
        gains.append(max(0.0, change))
        losses.append(max(0.0, -change))
    avg_gain, avg_loss = _wilder(gains, period), _wilder(losses, period)
    result = [None] * len(closes)
    for index in range(len(closes)):
        if avg_gain[index] is None or avg_loss[index] is None:
            continue
        if avg_loss[index] == 0:
            result[index] = 100.0 if avg_gain[index] > 0 else 50.0
        else:
            result[index] = 100.0 - 100.0 / (1.0 + avg_gain[index] / avg_loss[index])
    return result


def _atr_adx(highs, lows, closes, period=14):
    true_range, plus_dm, minus_dm = [], [], []
    for index in range(len(closes)):
        if index == 0:
            true_range.append(highs[index] - lows[index])
            plus_dm.append(0.0)
            minus_dm.append(0.0)
            continue
        up_move = highs[index] - highs[index - 1]
        down_move = lows[index - 1] - lows[index]
        plus_dm.append(up_move if up_move > down_move and up_move > 0 else 0.0)
        minus_dm.append(down_move if down_move > up_move and down_move > 0 else 0.0)
        true_range.append(max(
            highs[index] - lows[index],
            abs(highs[index] - closes[index - 1]),
            abs(lows[index] - closes[index - 1]),
        ))
    atr = _wilder(true_range, period)
    tr_smooth = _wilder(true_range, period)
    plus_smooth = _wilder(plus_dm, period)
    minus_smooth = _wilder(minus_dm, period)
    dx = [None] * len(closes)
    for index in range(len(closes)):
        if tr_smooth[index] is None or tr_smooth[index] == 0:
            continue
        plus_di = 100.0 * plus_smooth[index] / tr_smooth[index]
        minus_di = 100.0 * minus_smooth[index] / tr_smooth[index]
        denominator = plus_di + minus_di
        dx[index] = 100.0 * abs(plus_di - minus_di) / denominator if denominator else 0.0
    adx = [None] * len(closes)
    valid = [index for index, value in enumerate(dx) if value is not None]
    if len(valid) >= period:
        seed_indices = valid[:period]
        seed_index = seed_indices[-1]
        current = sum(dx[index] for index in seed_indices) / period
        adx[seed_index] = current
        for index in valid[period:]:
            current = (current * (period - 1) + dx[index]) / period
            adx[index] = current
    return atr, adx


def _rolling_percentile_rank(values, window=200, min_periods=50):
    """Trailing empirical percentile rank, including only observations <= current index."""
    result = [None] * len(values)
    for index, value in enumerate(values):
        if value is None or not math.isfinite(float(value)):
            continue
        sample = [float(item) for item in values[max(0, index - window + 1):index + 1]
                  if item is not None and math.isfinite(float(item))]
        if len(sample) >= min_periods:
            result[index] = sum(item <= float(value) for item in sample) / len(sample)
    return result


def _trend_score(close, sma20, sma50):
    if sma20 is None or sma50 is None:
        return 0.5
    votes = (close > sma20, close > sma50, sma20 > sma50)
    return sum(bool(value) for value in votes) / 3.0


def _complete_higher_timeframe(closes, timestamps, period_hours, bar_seconds=HOUR_SECONDS):
    period_seconds = period_hours * HOUR_SECONDS
    groups = defaultdict(list)
    for index, timestamp in enumerate(timestamps):
        bucket_start = int(timestamp // period_seconds) * period_seconds
        groups[bucket_start].append((timestamp, closes[index]))
    completed_closes, available_at = [], []
    for bucket_start in sorted(groups):
        rows = sorted(groups[bucket_start])
        if len(rows) != period_hours:
            continue
        expected = list(range(bucket_start, bucket_start + period_seconds, bar_seconds))
        if [row[0] for row in rows] != expected:
            continue
        completed_closes.append(rows[-1][1])
        available_at.append(bucket_start + period_seconds)
    ema20 = _ema(completed_closes, 20)
    ema50 = _ema(completed_closes, 50)
    trend_scores = [
        _trend_score(close, ema20[index], ema50[index])
        for index, close in enumerate(completed_closes)
    ]
    return available_at, completed_closes, ema20, ema50, trend_scores


def _pattern_bias(opens, highs, lows, closes, index):
    if index < 1:
        return []
    current_open, current_close = opens[index], closes[index]
    current_high, current_low = highs[index], lows[index]
    previous_open, previous_close = opens[index - 1], closes[index - 1]
    body = abs(current_close - current_open)
    lower_shadow = min(current_open, current_close) - current_low
    upper_shadow = current_high - max(current_open, current_close)
    total_range = current_high - current_low or 1.0
    patterns = []
    if lower_shadow > 2 * body and upper_shadow < body:
        patterns.append('MŁOT (byczy)')
    if upper_shadow > 2 * body and lower_shadow < body:
        patterns.append('SPADAJĄCA GWIAZDA (niedźwiedzi)')
    if previous_close < previous_open and current_close > current_open and current_close > previous_open and current_open < previous_close:
        patterns.append('OBJĘCIE HOSSY (bycze)')
    if previous_close > previous_open and current_close < current_open and current_close < previous_open and current_open > previous_close:
        patterns.append('OBJĘCIE BESSY (niedźwiedzie)')
    if body < total_range * 0.1:
        patterns.append('DOJI (niezdecydowanie)')
    return patterns


def build_quote_snapshot_factory(quote_bars, instrument, *, timeframe='1h', bar_minutes=None, session_timezone='Europe/Warsaw', indicator_price_side='mid'):
    """Precompute causal MarketSnapshots from BID/ASK OHLC rows at the chosen interval.

    ``quote_bars`` must contain UTC epoch-second timestamps and executable
    BID/ASK OHLC. The returned callable accepts the original bar index.
    """
    if not isinstance(quote_bars, (list, tuple)) or len(quote_bars) < 3:
        raise ValueError('at least three BID/ASK bars are required')
    if bar_minutes is None:
        normalized = timeframe.lower()
        bar_minutes = {'15m': 15, 'm15': 15, '1h': 60, 'h1': 60}.get(normalized)
    if not isinstance(bar_minutes, int) or bar_minutes <= 0 or 1440 % bar_minutes:
        raise ValueError('bar_minutes must be a positive divisor of 1,440')
    if indicator_price_side not in ('mid', 'bid', 'ask'):
        raise ValueError('indicator_price_side must be mid, bid, or ask')
    bar_seconds = bar_minutes * 60
    tz = ZoneInfo(session_timezone)
    timestamps, opens, highs, lows, closes, volumes, volume_present = [], [], [], [], [], [], []
    previous_timestamp = None
    for row in quote_bars:
        timestamp = float(row['timestamp'])
        if not math.isfinite(timestamp) or (previous_timestamp is not None and timestamp <= previous_timestamp):
            raise ValueError('quote timestamps must be finite and strictly increasing')
        previous_timestamp = timestamp
        values = {}
        for field in ('open', 'high', 'low', 'close'):
            bid, ask = float(row[f'bid_{field}']), float(row[f'ask_{field}'])
            if not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask):
                raise ValueError(f'invalid or crossed BID/ASK {field} quote')
            values[field] = bid if indicator_price_side == 'bid' else (ask if indicator_price_side == 'ask' else (bid + ask) / 2.0)
        if values['high'] < max(values['open'], values['close'], values['low']) or values['low'] > min(values['open'], values['close'], values['high']):
            raise ValueError('invalid midpoint OHLC range')
        timestamps.append(timestamp)
        opens.append(values['open'])
        highs.append(values['high'])
        lows.append(values['low'])
        closes.append(values['close'])
        has_volume = row.get('volume') not in (None, '')
        volume_value = float(row.get('volume', 0.0) or 0.0) if has_volume else 0.0
        if not math.isfinite(volume_value) or volume_value < 0:
            raise ValueError('volume values must be finite and non-negative')
        volumes.append(volume_value)
        volume_present.append(has_volume)

    sma20, sma50 = _sma(closes, 20), _sma(closes, 50)
    ema20, ema50, ema200 = _ema(closes, 20), _ema(closes, 50), _ema(closes, 200)
    rsi = _rsi(closes)
    atr, adx = _atr_adx(highs, lows, closes)
    atr_pct_series = [
        (atr[index] / closes[index] * 100.0) if atr[index] is not None and closes[index] else None
        for index in range(len(closes))
    ]
    atr_pct_percentile = _rolling_percentile_rank(atr_pct_series, window=200, min_periods=50)
    h4 = _complete_higher_timeframe(closes, timestamps, 4, bar_seconds)
    d1 = _complete_higher_timeframe(closes, timestamps, 24, bar_seconds)
    h4_available, _, _, _, h4_trends = h4
    d1_available, _, _, _, d1_trends = d1

    # Pine-v5 M15 candidate inputs. They are calculated from midpoint OHLC;
    # volume remains unavailable unless the source CSV explicitly contains it.
    bb_mid = _sma(closes, 20)
    bb_std = [None] * len(closes)
    for i in range(19, len(closes)):
        window = closes[i - 19:i + 1]
        mean = bb_mid[i]
        bb_std[i] = math.sqrt(sum((value - mean) ** 2 for value in window) / 20)
    bb_upper = [None if bb_mid[i] is None else bb_mid[i] + 2 * bb_std[i] for i in range(len(closes))]
    bb_lower = [None if bb_mid[i] is None else bb_mid[i] - 2 * bb_std[i] for i in range(len(closes))]
    bb_width_pct_series = [
        ((bb_upper[i] - bb_lower[i]) / closes[i] * 100.0)
        if bb_upper[i] is not None and closes[i] else None
        for i in range(len(closes))
    ]
    bb_width_percentile = _rolling_percentile_rank(
        bb_width_pct_series, window=200, min_periods=50)
    rsi7 = _rsi(closes, 7)
    volume_sma20 = _sma(volumes, 20)
    highest, lowest = [None] * len(closes), [None] * len(closes)
    raw_stoch = [None] * len(closes)
    for i in range(4, len(closes)):
        highest[i], lowest[i] = max(highs[i - 4:i + 1]), min(lows[i - 4:i + 1])
        width = highest[i] - lowest[i]
        raw_stoch[i] = 100 * (closes[i] - lowest[i]) / width if width > 0 else 50.0
    stoch_k_raw = [None] * len(closes)
    for i in range(len(closes)):
        if i >= 2 and all(value is not None for value in raw_stoch[i - 2:i + 1]):
            stoch_k_raw[i] = sum(raw_stoch[i - 2:i + 1]) / 3
    stoch_d = [None] * len(closes)
    for i in range(len(closes)):
        if i >= 2 and all(value is not None for value in stoch_k_raw[i - 2:i + 1]):
            stoch_d[i] = sum(stoch_k_raw[i - 2:i + 1]) / 3

    session_allowed, weekdays, raw_long, raw_short = [], [], [], []
    for i, timestamp in enumerate(timestamps):
        local = datetime.fromtimestamp(timestamp, timezone.utc).astimezone(tz)
        minute = local.hour * 60 + local.minute
        in_eu = 9 * 60 <= minute < 14 * 60 + 30
        in_us = 15 * 60 + 45 <= minute < 21 * 60 + 30
        session_allowed.append(in_eu or in_us)
        weekdays.append(local.weekday() < 5)
        slope = None
        if i >= 16 and ema200[i] is not None and ema200[i - 16] not in (None, 0):
            slope = (ema200[i] - ema200[i - 16]) / ema200[i - 16] * 100
        atr_pct = atr[i] / closes[i] * 100 if atr[i] is not None and closes[i] else 0.0
        vol_window_ok = i >= 19 and all(volume_present[i - 19:i + 1])
        vol_ok = (vol_window_ok and volume_sma20[i] is not None and volumes[i] > volume_sma20[i])
        cross_up = (i > 0 and stoch_k_raw[i] is not None and stoch_d[i] is not None
                    and stoch_k_raw[i - 1] is not None and stoch_d[i - 1] is not None
                    and stoch_k_raw[i - 1] <= stoch_d[i - 1] and stoch_k_raw[i] > stoch_d[i])
        cross_down = (i > 0 and stoch_k_raw[i] is not None and stoch_d[i] is not None
                      and stoch_k_raw[i - 1] is not None and stoch_d[i - 1] is not None
                      and stoch_k_raw[i - 1] >= stoch_d[i - 1] and stoch_k_raw[i] < stoch_d[i])
        base = session_allowed[i] and weekdays[i] and atr_pct > 0.05 and vol_ok
        raw_long.append(bool(base and bb_lower[i] is not None and closes[i] < bb_lower[i]
                             and cross_up and stoch_k_raw[i] < 20 and ema200[i] is not None
                             and closes[i] > ema200[i] and slope is not None and slope > 0.015
                             and rsi7[i] is not None and rsi7[i] < 30))
        raw_short.append(bool(base and bb_upper[i] is not None and closes[i] > bb_upper[i]
                              and cross_down and stoch_k_raw[i] > 80 and ema200[i] is not None
                              and closes[i] < ema200[i] and slope is not None and slope < -0.015
                              and rsi7[i] is not None and rsi7[i] > 70))

    snapshots = []
    for index, timestamp in enumerate(timestamps):
        decision_at = timestamp + bar_seconds
        score_1h = _trend_score(closes[index], sma20[index], sma50[index])
        h4_index = bisect_right(h4_available, decision_at) - 1
        d1_index = bisect_right(d1_available, decision_at) - 1
        score_4h = h4_trends[h4_index] if h4_index >= 0 else 0.5
        score_1d = d1_trends[d1_index] if d1_index >= 0 else 0.5
        trend_score = (score_1h * 0.25 + score_4h * 0.15 + score_1d * 0.25) / 0.65
        higher_trend_score = (score_4h * 0.15 + score_1d * 0.25) / 0.40
        higher_tf_trend = (1.0 if higher_trend_score > 0.55
                           else (-1.0 if higher_trend_score < 0.45 else 0.0))

        atr_value = atr[index]
        pullback_long = pullback_short = False
        if index > 0 and atr_value and atr[index - 1] and ema20[index] is not None and ema20[index - 1] is not None:
            tolerance = 0.15 * atr[index - 1]
            pullback_long = (
                lows[index - 1] <= ema20[index - 1] + tolerance
                and closes[index] > closes[index - 1]
                and closes[index] >= ema20[index]
                and closes[index] > opens[index]
            )
            pullback_short = (
                highs[index - 1] >= ema20[index - 1] - tolerance
                and closes[index] < closes[index - 1]
                and closes[index] <= ema20[index]
                and closes[index] < opens[index]
            )

        volume_vwap = None
        if index >= 19 and all(volume_present[index - 19:index + 1]) and sum(volumes[index - 19:index + 1]) > 0:
            volume_window = volumes[index - 19:index + 1]
            volume_vwap = sum(price * volume for price, volume in zip(closes[index - 19:index + 1], volume_window)) / sum(volume_window)
        order_flow = None
        volume_profile = None
        volume_start = max(0, index - 59)
        if all(volume_present[volume_start:index + 1]) and any(volumes[volume_start:index + 1]):
            buy_volume = sell_volume = 0.0
            for j in range(max(1, index - 59), index + 1):
                if closes[j] > closes[j - 1]:
                    buy_volume += volumes[j]
                elif closes[j] < closes[j - 1]:
                    sell_volume += volumes[j]
            total_flow = buy_volume + sell_volume
            order_flow = {'delta_percent': (buy_volume - sell_volume) / total_flow * 100 if total_flow else 0.0}
            profile_start = max(0, index - 159)
            profile_prices = closes[profile_start:index + 1]
            profile_volumes = volumes[profile_start:index + 1]
            low_price, high_price = min(profile_prices), max(profile_prices)
            if high_price > low_price:
                bins = [0.0] * 10
                step = (high_price - low_price) / 10
                for price, volume in zip(profile_prices, profile_volumes):
                    slot = min(9, int((price - low_price) / step))
                    bins[slot] += volume
                poc_slot = max(range(10), key=lambda slot: bins[slot])
                volume_profile = {'poc': low_price + poc_slot * step}

        indicators = {
            'price': closes[index], 'open': opens[index], 'high': highs[index],
            'low': lows[index], 'close': closes[index],
            'sma20': sma20[index], 'sma50': sma50[index],
            'ema20': ema20[index], 'ema50': ema50[index], 'ema200': ema200[index],
            'rsi': rsi[index] if rsi[index] is not None else 50.0,
            'atr': atr_value if atr_value is not None else 0.0,
            'adx': adx[index] if adx[index] is not None else 0.0,
            'bb_mid': bb_mid[index], 'bb_upper': bb_upper[index], 'bb_lower': bb_lower[index],
            'ema_slope_pct': ((ema200[index] - ema200[index - 16]) / ema200[index - 16] * 100)
            if index >= 16 and ema200[index] is not None and ema200[index - 16] not in (None, 0) else None,
            'rsi7': rsi7[index], 'stoch_k': stoch_k_raw[index], 'stoch_d': stoch_d[index],
            'volume': volumes[index] if volume_present[index] else None,
            'volume_sma20': volume_sma20[index] if index >= 19 and all(volume_present[index - 19:index + 1]) else None,
            'atr_pct': (atr_value / closes[index] * 100) if atr_value is not None and closes[index] else 0.0,
            'atr_pct_percentile': atr_pct_percentile[index],
            'bb_width_pct': ((bb_upper[index] - bb_lower[index]) / closes[index] * 100)
            if bb_upper[index] is not None and closes[index] else None,
            'bb_width_percentile': bb_width_percentile[index],
            'prev_high': highs[index - 1] if index > 0 else None,
            'prev_low': lows[index - 1] if index > 0 else None,
            'prev_raw_long_setup': raw_long[index - 1] if index > 0 else False,
            'prev_raw_short_setup': raw_short[index - 1] if index > 0 else False,
            'long_confirmed': bool(index > 0 and raw_long[index - 1] and closes[index] > highs[index - 1] and ema200[index] is not None and closes[index] > ema200[index]),
            'short_confirmed': bool(index > 0 and raw_short[index - 1] and closes[index] < lows[index - 1] and ema200[index] is not None and closes[index] < ema200[index]),
            'vwap': volume_vwap,
            'candlestick_patterns': _pattern_bias(opens, highs, lows, closes, index),
            'order_flow': order_flow,
            'volume_profile': volume_profile,
            'active_sr_direction': None,
            'higher_tf_trend': higher_tf_trend,
            'pullback_long_confirmed': pullback_long,
            'pullback_short_confirmed': pullback_short,
        }
        features = {
            'rsi_centered': (indicators['rsi'] - 50.0) / 50.0,
            'atr_pct': indicators['atr'] / closes[index] if closes[index] else 0.0,
            'atr_pct_percentile': atr_pct_percentile[index],
            'ema20_distance_atr': (closes[index] - ema20[index]) / atr_value
            if ema20[index] is not None and atr_value else 0.0,
            'trend_score': trend_score,
        }
        snapshots.append(MarketSnapshot(
            instrument=instrument,
            timestamp=datetime.fromtimestamp(decision_at, timezone.utc),
            timeframe=timeframe,
            price=closes[index],
            indicators=indicators,
            features=features,
            context={
                'trend_score': trend_score,
                'higher_timeframe_trend_score': higher_trend_score,
                'higher_timeframe_availability': {
                    '4h_completed': h4_index >= 0,
                    '1d_completed': d1_index >= 0,
                },
                'volume_available': index >= 19 and all(volume_present[index - 19:index + 1]),
                'historical_research_snapshot': True,
            'session_allowed': session_allowed[index],
            'weekday': weekdays[index],
            'session_end': (not session_allowed[index] and datetime.fromtimestamp(timestamp, timezone.utc).astimezone(tz).hour >= 21),
            },
        ))

    return lambda index: snapshots[index]
