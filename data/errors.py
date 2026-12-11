"""Structured diagnostics for market-data fetch failures."""

import json
from datetime import datetime

import pytz


def append_data_error(
    file_path, source, name, symbol, reason, logger, *, now=None,
):
    """Append one structured fetch error without interrupting the caller."""
    try:
        record = {
            "timestamp": (now or datetime.now(pytz.utc)).isoformat(),
            "source": source,
            "name": name,
            "symbol": symbol,
            "reason": str(reason)[:300],
        }
        with open(file_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.error("Nie udało się zapisać do %s: %s", file_path, exc)
    logger.warning("[%s] Błąd danych dla %s (%s): %s", source, name, symbol, reason)


def log_missing_api_key_once(
    logged_keys, source, name, symbol, key_name, file_path, logger,
    *, log_error=None,
):
    """Log a missing provider key once per key while preserving fallback use."""
    if key_name in logged_keys:
        return
    logger.warning("Brak %s; używam świeżego cache lub fallbacku.", key_name)
    reason = f"brak {key_name}"
    if log_error is not None:
        log_error(source, name, symbol, reason)
    else:
        append_data_error(
            file_path, source, name, symbol, reason, logger,
        )
    logged_keys.add(key_name)
