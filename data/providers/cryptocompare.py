"""CryptoCompare historical OHLCV provider implementation.

Provider dependencies are injected from the orchestration layer. Request
pacing, retry policy, credentials, telemetry and fallback remain owned by
their existing shared components.
"""


def _cryptocompare_params(interval):
    """Return endpoint, aggregate and row limit for a supported interval."""
    if interval == "5m":
        return "histominute", 5, 200
    if interval == "15m":
        return "histominute", 15, 200
    if interval == "60m":
        return "histohour", 1, 500
    if interval == "1d":
        return "histoday", 1, 120
    return None, None, None


def fetch_cryptocompare_data(
    name,
    interval="15m",
    range_period="1d",
    *,
    api_key,
    symbols,
    base_url,
    http_get_with_retry,
    log_data_error,
    log_missing_api_key_once,
    api_usage,
):
    """Fetch CryptoCompare OHLCV; return None for provider/fetch failures."""
    fsym = symbols.get(name)
    if not fsym:
        return None
    if not api_key:
        log_missing_api_key_once(
            "cryptocompare", name, fsym, "CRYPTOCOMPARE_API_KEY"
        )
        return None

    endpoint, aggregate, limit = _cryptocompare_params(interval)
    if endpoint is None:
        log_data_error(
            "cryptocompare", name, fsym, f"nieznany interwał {interval}"
        )
        return None

    url = f"{base_url}/{endpoint}"
    params = {
        "fsym": fsym, "tsym": "USD",
        "aggregate": aggregate, "limit": limit,
    }
    headers = {"authorization": f"Apikey {api_key}"}
    resp, err = http_get_with_retry(
        url, params=params, headers=headers, timeout=10, retries=2
    )
    if resp is None:
        log_data_error("cryptocompare", name, fsym, err)
        return None
    try:
        payload = resp.json()
        if payload.get("Response") != "Success":
            api_error = str(payload.get("Message", payload))
            if any(
                token in api_error.lower()
                for token in ("rate limit", "quota", "limit exceeded")
            ):
                api_usage.record(
                    "cryptocompare", 200, resp.headers,
                    error=api_error, count_request=False,
                )
                rate_limit = payload.get("RateLimit") or {}
                api_usage.record_quota_details("cryptocompare", rate_limit)
                cooldown = api_usage.cryptocompare_cooldown_seconds(
                    rate_limit
                )
                api_usage.block_provider(
                    "cryptocompare", cooldown,
                    reason="CryptoCompare quota exhausted",
                )
            log_data_error(
                "cryptocompare", name, fsym,
                f"API zwróciło błąd: {api_error}",
            )
            return None

        rows = payload.get("Data", {}).get("Data", [])
        opens, highs, lows, closes, volumes, timestamps = (
            [], [], [], [], [], []
        )
        for row in rows:
            opening = row.get("open")
            high = row.get("high")
            low = row.get("low")
            close = row.get("close")
            if (
                None in (opening, high, low, close)
                or (opening == 0 and high == 0 and low == 0 and close == 0)
            ):
                continue
            opens.append(opening)
            highs.append(high)
            lows.append(low)
            closes.append(close)
            volumes.append(row.get("volumeto", 0) or 0)
            timestamps.append(row.get("time"))

        if len(closes) < 10:
            log_data_error(
                "cryptocompare", name, fsym,
                f"za mało świec w odpowiedzi ({len(closes)})",
            )
            return None
        return {
            "prices": closes, "highs": highs, "lows": lows,
            "volumes": volumes, "opens": opens,
            "timestamps": timestamps,
        }
    except (ValueError, KeyError, TypeError) as exc:
        log_data_error(
            "cryptocompare", name, fsym, f"błąd parsowania: {exc}"
        )
        return None
