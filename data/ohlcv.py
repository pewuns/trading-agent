"""Pure OHLCV parsing and aggregation helpers used by market data fetchers."""


def align_yahoo_ohlcv(quotes, timestamps):
    """Align Yahoo OHLCV columns by row and discard incomplete candles together."""
    closes = quotes.get('close', []) or []
    highs = quotes.get('high', []) or []
    lows = quotes.get('low', []) or []
    volumes = quotes.get('volume', []) or []
    opens = quotes.get('open', []) or []

    n = min(len(timestamps), len(closes), len(highs), len(lows), len(volumes), len(opens))
    aligned = []
    for i in range(n):
        row = (opens[i], highs[i], lows[i], closes[i], volumes[i])
        if timestamps[i] is not None and None not in row:
            aligned.append((timestamps[i], *row))

    if len(aligned) < 10:
        return None

    timestamps_a, opens_a, highs_a, lows_a, closes_a, volumes_a = zip(*aligned)
    return {
        'prices': list(closes_a),
        'highs': list(highs_a),
        'lows': list(lows_a),
        'volumes': list(volumes_a),
        'opens': list(opens_a),
        'timestamps': list(timestamps_a),
    }


def resample_ohlcv(data, group_size=4):
    """Aggregate contiguous lower-timeframe candles without crossing market gaps.

    When source timestamps are present, an incomplete group is discarded and a
    session/data gap starts a fresh group. This avoids synthetic candles that
    combine the end of one session with the beginning of the next.
    """
    if not data or len(data.get('prices', [])) < group_size:
        return None
    fields = ('opens', 'highs', 'lows', 'prices', 'volumes')
    count = min(len(data.get(field, [])) for field in fields)
    timestamps = data.get('timestamps', [])
    groups = []
    if len(timestamps) >= count:
        current = []
        for index in range(count):
            if current and float(timestamps[index]) - float(timestamps[current[-1]]) > 5400:
                if len(current) >= group_size:
                    groups.extend(current[offset:offset + group_size]
                                  for offset in range(0, len(current) - group_size + 1, group_size))
                current = []
            current.append(index)
        if len(current) >= group_size:
            groups.extend(current[offset:offset + group_size]
                          for offset in range(0, len(current) - group_size + 1, group_size))
    else:
        groups = [list(range(offset, min(offset + group_size, count)))
                  for offset in range(0, count, group_size)
                  if len(range(offset, min(offset + group_size, count))) == group_size]

    result = {'opens': [], 'highs': [], 'lows': [], 'prices': [], 'volumes': []}
    result_timestamps = []
    for indices in groups:
        result['opens'].append(data['opens'][indices[0]])
        result['highs'].append(max(data['highs'][index] for index in indices))
        result['lows'].append(min(data['lows'][index] for index in indices))
        result['prices'].append(data['prices'][indices[-1]])
        result['volumes'].append(sum(data['volumes'][index] for index in indices))
        if len(timestamps) >= count:
            result_timestamps.append(timestamps[indices[-1]])
    if len(result['prices']) < 5:
        return None
    if result_timestamps:
        result['timestamps'] = result_timestamps
    return result
