"""Provider routing for market price snapshots."""

def fetch_price_with_fallback(name, symbol, interval, range_period, crypto_symbols, forex_symbols, fetch_cryptocompare, fetch_twelvedata, fetch_yahoo, log_data_error):
    """Select the established provider order without owning provider implementations."""
    if name in crypto_symbols:
        data = fetch_cryptocompare(name, interval, range_period)
        if data:
            return data, "cryptocompare"
        data = fetch_yahoo(symbol, interval, range_period)
        if data:
            return data, "yahoo"
        log_data_error("all_sources", name, symbol, "CryptoCompare i Yahoo zawiodły w tym cyklu")
        return None, None
    if name in forex_symbols:
        data = fetch_twelvedata(name, interval, range_period)
        if data:
            return data, "twelvedata"
        data = fetch_yahoo(symbol, interval, range_period)
        if data:
            return data, "yahoo"
        log_data_error("all_sources", name, symbol, "Twelve Data i Yahoo zawiodły w tym cyklu")
        return None, None
    data = fetch_yahoo(symbol, interval, range_period)
    if data:
        return data, "yahoo"
    log_data_error("yahoo", name, symbol, "Yahoo nie zwróciło danych w tym cyklu")
    return None, None
