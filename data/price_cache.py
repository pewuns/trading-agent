"""Persistent price-request cache primitives, independent from agent orchestration."""
import json
import os
from datetime import datetime

from data_request_controls import interval_cache_is_fresh


def load_price_request_cache(path):
    """Load a JSON mapping; missing, malformed, or non-mapping files are empty."""
    try:
        with open(path, encoding="utf-8") as stream:
            value = json.load(stream)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save_price_request_cache(cache, path, logger=None, warning_message="Unable to save price request cache"):
    """Atomically persist cache JSON and clean up a failed temporary write."""
    temp = path + ".tmp"
    try:
        with open(temp, "w", encoding="utf-8") as stream:
            json.dump(cache, stream, ensure_ascii=False)
        os.replace(temp, path)
        return True
    except OSError as exc:
        if logger is not None:
            logger.warning("%s: %s", warning_message, exc)
        try:
            os.unlink(temp)
        except OSError:
            pass
        return False


def cached_price_result(entry, interval, now, stale=False, datetime_parser=None):
    """Return a still-fresh successful snapshot without extending its age."""
    if not isinstance(entry, dict):
        return None, None
    data = entry.get("data")
    fetched_at = entry.get("fetched_at")
    if not data or not fetched_at:
        return None, None
    try:
        if datetime_parser is None:
            parsed = datetime.fromisoformat(str(fetched_at).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                return None, None
        else:
            parsed = datetime_parser(fetched_at)
        age = (now - parsed).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return None, None
    if not interval_cache_is_fresh(interval, age):
        return None, None
    source = entry.get("source", "unknown")
    return data, f"stale-cache:{source}" if stale else source
