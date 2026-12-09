"""Twelve Data time-series provider for forex OHLCV."""

def fetch_twelvedata_data(
    name, interval="15m", range_period="1d", *, api_key, symbols,
    interval_map, outputsize_map, base_url, http_get_with_retry,
    log_data_error, log_missing_api_key_once, api_usage, as_utc_datetime,
    sleep,
):
    """Fetch Twelve Data OHLCV while preserving the original provider contract."""
    symbol = symbols.get(name)
    if not symbol:
        return None
    if not api_key:
        log_missing_api_key_once("twelvedata", name, symbol, "TWELVEDATA_API_KEY")
        return None
    td_interval = interval_map.get(interval)
    if not td_interval:
        return None
    outputsize = outputsize_map.get(interval, 100)
    params = {
        "symbol": symbol, "interval": td_interval, "outputsize": outputsize,
        "apikey": api_key, "timezone": "UTC",
    }
    pacing_delay = api_usage.seconds_until_slot("twelvedata", 8.0)
    if pacing_delay > 0:
        sleep(pacing_delay)
    resp, err = http_get_with_retry(base_url, params=params, timeout=10, retries=2)
    if resp is None:
        log_data_error("twelvedata", name, symbol, err)
        return None
    try:
        payload = resp.json()
        if payload.get("status") == "error":
            api_error = str(payload.get("message", payload))
            if any(token in api_error.lower() for token in ("rate limit", "quota", "credits", "limit exceeded")):
                api_usage.record("twelvedata", 200, resp.headers, error=api_error, count_request=False)
            log_data_error("twelvedata", name, symbol, f"API zwróciło błąd: {api_error}")
            return None
        values = list(reversed(payload.get("values", [])))
        opens, highs, lows, closes, volumes, timestamps = [], [], [], [], [], []
        for value in values:
            try:
                row = (
                    float(value["open"]), float(value["high"]), float(value["low"]),
                    float(value["close"]), float(value.get("volume", 0) or 0),
                    as_utc_datetime(value["datetime"]).timestamp(),
                )
            except (KeyError, ValueError, TypeError, OverflowError):
                continue
            opens.append(row[0]); highs.append(row[1]); lows.append(row[2])
            closes.append(row[3]); volumes.append(row[4]); timestamps.append(row[5])
        if len(closes) < 10:
            log_data_error("twelvedata", name, symbol, f"za mało świec w odpowiedzi ({len(closes)})")
            return None
        return {
            "prices": closes, "highs": highs, "lows": lows,
            "volumes": volumes, "opens": opens, "timestamps": timestamps,
        }
    except (ValueError, KeyError) as exc:
        log_data_error("twelvedata", name, symbol, f"błąd parsowania: {exc}")
        return None
