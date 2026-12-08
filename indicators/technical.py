"""Pure technical-indicator calculations shared by live analysis and research."""

def estimate_bar_range_volatility_proxy(highs, lows, closes):
    """
    Yahoo Finance nie udostępnia realnego spreadu bid/ask.
    To wyłącznie diagnostyczne proxy zmienności świec (średni (high-low)/close
    z ostatnich pięciu świec). Nigdy nie używamy go jako spreadu ani filtra kosztów.
    """
    if len(closes) < 5:
        return None
    window_h = highs[-5:]
    window_l = lows[-5:]
    window_c = closes[-5:]
    ranges = [(h - l) / c for h, l, c in zip(window_h, window_l, window_c) if c]
    if not ranges:
        return None
    return sum(ranges) / len(ranges)

def calculate_vwap(prices, volumes):
    if not prices or not volumes or len(volumes) < len(prices):
        return None
    total_volume = sum(volumes)
    if total_volume == 0:
        return None
    return sum(p * v for p, v in zip(prices, volumes)) / total_volume

def detect_candlestick_patterns(opens, highs, lows, closes):
    patterns = []
    if len(closes) < 3 or not opens:
        return patterns

    o1, c1 = opens[-1], closes[-1]
    h1, l1 = highs[-1], lows[-1]
    o2, c2 = opens[-2], closes[-2]

    body = abs(c1 - o1)
    lower_shadow = min(o1, c1) - l1
    upper_shadow = h1 - max(o1, c1)
    total_range = h1 - l1 if h1 != l1 else 1

    if lower_shadow > 2 * body and upper_shadow < body:
        patterns.append('MŁOT (byczy)')
    if upper_shadow > 2 * body and lower_shadow < body:
        patterns.append('SPADAJĄCA GWIAZDA (niedźwiedzi)')
    if c2 < o2 and c1 > o1 and c1 > o2 and o1 < c2:
        patterns.append('OBJĘCIE HOSSY (bycze)')
    if c2 > o2 and c1 < o1 and c1 < o2 and o1 > c2:
        patterns.append('OBJĘCIE BESSY (niedźwiedzie)')
    if body < total_range * 0.1:
        patterns.append('DOJI (niezdecydowanie)')

    return patterns

def patterns_directional_bias(patterns):
    """Zwraca 'bull', 'bear' albo None - liczone RAZ, nie per-formacja,
    żeby kilka formacji jednocześnie nie zawyżało score'u sztucznie."""
    has_bull = any('bycz' in p.lower() or 'hossy' in p.lower() for p in patterns)
    has_bear = any('niedźwiedzi' in p.lower() or 'bessy' in p.lower() for p in patterns)
    if has_bull and not has_bear:
        return 'bull'
    if has_bear and not has_bull:
        return 'bear'
    return None

def calculate_order_flow(closes, volumes):
    if len(closes) < 2 or not volumes:
        return {'delta': 0, 'delta_percent': 0}

    buy_volume = 0
    sell_volume = 0
    for i in range(1, len(closes)):
        if i < len(volumes):
            if closes[i] > closes[i - 1]:
                buy_volume += volumes[i]
            elif closes[i] < closes[i - 1]:
                sell_volume += volumes[i]

    delta = buy_volume - sell_volume
    total = buy_volume + sell_volume
    return {'delta': delta, 'delta_percent': (delta / total * 100) if total > 0 else 0}

def calculate_volume_profile(prices, volumes, bins=10):
    if len(prices) < 10 or not volumes:
        return None
    min_price = min(prices)
    max_price = max(prices)
    price_range = max_price - min_price
    if price_range == 0:
        return None

    bin_size = price_range / bins
    profile = {}
    for i in range(bins):
        bin_low = min_price + i * bin_size
        bin_high = min_price + (i + 1) * bin_size
        bin_volume = 0
        for j in range(len(prices)):
            if bin_low <= prices[j] < bin_high and j < len(volumes):
                bin_volume += volumes[j]
        profile[f"{bin_low:.2f}"] = bin_volume

    poc = max(profile, key=profile.get)
    return {'poc': float(poc), 'profile': profile}

def calculate_adx(highs, lows, closes, period=14):
    """ADX (Average Directional Index) - siła trendu, niezależnie od kierunku.
    Używane do rozróżnienia reżimu TREND (warto podążać za trendem) od RANGE
    (rynek się konsoliduje, lepiej sprawdza się mean-reversion od wsparć/oporów)."""
    if len(closes) < period * 2:
        return None

    plus_dm, minus_dm, trs = [], [], []
    for i in range(1, len(closes)):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0)
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        trs.append(tr)

    def wilder_smooth(arr, period):
        if len(arr) < period:
            return []
        smoothed = [sum(arr[:period])]
        for x in arr[period:]:
            smoothed.append(smoothed[-1] - (smoothed[-1] / period) + x)
        return smoothed

    tr_s = wilder_smooth(trs, period)
    plus_dm_s = wilder_smooth(plus_dm, period)
    minus_dm_s = wilder_smooth(minus_dm, period)
    if not tr_s or not plus_dm_s or not minus_dm_s:
        return None

    n = min(len(tr_s), len(plus_dm_s), len(minus_dm_s))
    plus_di = [100 * (plus_dm_s[i] / tr_s[i]) if tr_s[i] else 0 for i in range(n)]
    minus_di = [100 * (minus_dm_s[i] / tr_s[i]) if tr_s[i] else 0 for i in range(n)]
    dx = [100 * abs(plus_di[i] - minus_di[i]) / (plus_di[i] + minus_di[i])
          if (plus_di[i] + minus_di[i]) else 0 for i in range(n)]

    if len(dx) < period:
        return sum(dx) / len(dx) if dx else None
    return sum(dx[-period:]) / period

def calculate_support_resistance(prices, lookback=160, highs=None, lows=None, atr=None):
    """Point-in-time pivot zones; legacy scalar fields remain for callers."""
    if highs is None or lows is None or atr is None:
        if len(prices) < 20:
            return {'support': None, 'resistance': None, 'nearest_level': None}
        recent = prices[-min(lookback, len(prices)):]
        support, resistance, current = min(recent), max(recent), prices[-1]
        return {'support': support, 'resistance': resistance,
                'nearest_level': 'SUPPORT' if current - support < resistance - current else 'RESISTANCE'}
    from support_resistance import analyze_support_resistance
    analysis = analyze_support_resistance(highs, lows, prices, atr, lookback=lookback)
    support_zone = analysis['nearest_support']
    resistance_zone = analysis['nearest_resistance']
    current = float(prices[-1])
    support = support_zone['price'] if support_zone else None
    resistance = resistance_zone['price'] if resistance_zone else None
    nearest = None
    if support is not None or resistance is not None:
        nearest = 'SUPPORT' if resistance is None or (support is not None and current-support <= resistance-current) else 'RESISTANCE'
    return {
        'support': support, 'resistance': resistance, 'nearest_level': nearest,
        **analysis,
    }

def calculate_base_indicators(data):
    if not data or len(data['prices']) < 20:
        return None
    prices = data['prices']
    highs = data['highs']
    lows = data['lows']
    current_price = prices[-1]

    def sma(arr, period):
        if len(arr) < period:
            return None
        return sum(arr[-period:]) / period

    def rsi(arr, period=14):
        if len(arr) < period + 1:
            return 50
        gains, losses = [], []
        for i in range(1, len(arr)):
            change = arr[i] - arr[i - 1]
            gains.append(max(0, change))
            losses.append(max(0, -change))
        avg_gain = sum(gains[-period:]) / period
        avg_loss = sum(losses[-period:]) / period
        if avg_loss == 0:
            return 100
        return 100 - (100 / (1 + avg_gain / avg_loss))

    def atr(highs, lows, closes, period=14):
        if len(closes) < period + 1:
            return 0
        trs = []
        for i in range(1, len(closes)):
            tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
            trs.append(tr)
        return sum(trs[-period:]) / period

    sma20 = sma(prices, 20)
    sma50 = sma(prices, 50)

    def ema_series(arr, period):
        if len(arr) < period:
            return []
        multiplier = 2 / (period + 1)
        current = sum(arr[:period]) / period
        values = [None] * (period - 1) + [current]
        for value in arr[period:]:
            current = (value - current) * multiplier + current
            values.append(current)
        return values

    ema20_values = ema_series(prices, 20)
    ema50_values = ema_series(prices, 50)
    ema200_values = ema_series(prices, 200)
    ema12_values = ema_series(prices, 12)
    ema26_values = ema_series(prices, 26)
    macd_histogram = None
    if ema12_values and ema26_values:
        macd_values = [a - b for a, b in zip(ema12_values[25:], ema26_values[25:])]
        signal_values = ema_series(macd_values, 9)
        if signal_values:
            macd_histogram = macd_values[-1] - signal_values[-1]

    rsi_val = rsi(prices)
    atr_val = atr(highs, lows, prices)
    atr_percent = (atr_val / current_price) * 100 if current_price else 0
    avg_volume = sum(data['volumes'][-20:]) / min(len(data['volumes']), 20) if data.get('volumes') else 0

    return {
        'price': current_price,
        'sma20': sma20,
        'sma50': sma50,
        'ema20': ema20_values[-1] if ema20_values else None,
        'ema50': ema50_values[-1] if ema50_values else None,
        'ema200': ema200_values[-1] if ema200_values else None,
        'macd_histogram': macd_histogram,
        'rsi': rsi_val,
        'atr': atr_val,
        'atr_percent': atr_percent,
        'avg_volume': avg_volume,
        'highs': highs,
        'lows': lows,
        'opens': data.get('opens', []),
        'volumes': data.get('volumes', []),
    }

def calculate_full_indicators(data):
    base = calculate_base_indicators(data)
    if not base:
        return None

    prices = data['prices']
    volumes = data.get('volumes', [])
    highs = data['highs']
    lows = data['lows']
    opens = data.get('opens', [])

    vwap = calculate_vwap(prices, volumes)
    sr_levels = calculate_support_resistance(prices, highs=highs, lows=lows, atr=base.get('atr'))
    patterns = detect_candlestick_patterns(opens, highs, lows, prices)
    order_flow = calculate_order_flow(prices, volumes)
    volume_profile = calculate_volume_profile(prices, volumes)
    bar_range_volatility_proxy = estimate_bar_range_volatility_proxy(highs, lows, prices)

    base['vwap'] = vwap
    base['support'] = sr_levels.get('support')
    base['resistance'] = sr_levels.get('resistance')
    base['nearest_level'] = sr_levels.get('nearest_level')
    # Persist point-in-time S/R evidence for shadow records and the controlled dataset.
    base['support_distance_atr'] = sr_levels.get('nearest_support_distance_atr')
    base['resistance_distance_atr'] = sr_levels.get('nearest_resistance_distance_atr')
    base['support_strength'] = (sr_levels.get('nearest_support') or {}).get('strength')
    base['resistance_strength'] = (sr_levels.get('nearest_resistance') or {}).get('strength')
    base['support_touch_count'] = (sr_levels.get('nearest_support') or {}).get('touch_count')
    base['resistance_touch_count'] = (sr_levels.get('nearest_resistance') or {}).get('touch_count')
    base['price_behavior'] = sr_levels.get('price_behavior')
    base['support_zones'] = sr_levels.get('support_zones', [])
    base['resistance_zones'] = sr_levels.get('resistance_zones', [])
    base['candlestick_patterns'] = patterns
    base['order_flow'] = order_flow
    base['volume_profile'] = volume_profile
    base['bar_range_volatility_proxy'] = bar_range_volatility_proxy

    return base
