"""Yahoo Finance market-data provider implementation.

Dependencies are injected so this module remains independent from agent
orchestration while preserving the existing HTTP, logging and OHLCV contracts.
"""


def fetch_yahoo_data(
    symbol,
    interval="15m",
    range_period="5d",
    *,
    http_get_with_retry,
    log_data_error,
    align_ohlcv,
):
    """Fetch and align Yahoo chart OHLCV data; return None on provider errors."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    params = {"interval": interval, "range": range_period}
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36"
        )
    }
    resp, err = http_get_with_retry(
        url, params=params, headers=headers, timeout=10
    )
    if resp is None:
        log_data_error("yahoo", symbol, symbol, err)
        return None
    try:
        data = resp.json()
        result = data["chart"]["result"][0]
        quotes = result["indicators"]["quote"][0]
        aligned = align_ohlcv(quotes, result.get("timestamp", []) or [])
        if aligned is None:
            log_data_error(
                "yahoo", symbol, symbol, "za mało wyrównanych świec"
            )
            return None
        return aligned
    except (KeyError, IndexError, TypeError) as exc:
        log_data_error(
            "yahoo", symbol, symbol, f"błąd parsowania: {exc}"
        )
        return None
