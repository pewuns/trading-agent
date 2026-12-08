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
