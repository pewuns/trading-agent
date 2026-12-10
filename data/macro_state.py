"""State, history, and schedule helpers for macro intelligence."""
import json
from datetime import datetime, timezone
import os


def load_macro_state(path, logger):
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
    except Exception as exc:
        logger.warning(f"Nie udało się wczytać {path}: {exc}")
    return {"last_run": {}, "market_impact": {}, "analyzed_at": None}


def save_macro_state(state, path, logger):
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2, ensure_ascii=False)
    except Exception as exc:
        logger.error(f"Nie udało się zapisać {path}: {exc}")


def store_macro_events(events, path, logger, now=None):
    """Append every source event, sharing one fetch timestamp per batch."""
    try:
        fetched_at = (now or datetime.now(timezone.utc)).isoformat()
        with open(path, "a", encoding="utf-8") as handle:
            for event in events:
                handle.write(json.dumps({"fetched_at": fetched_at, "event": event}, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.error(f"Nie udało się zapisać {path}: {exc}")


def get_cached_macro_analysis(name, state, max_age_hours=12, now=None):
    analyzed_at = state.get("analyzed_at")
    if not analyzed_at:
        return None
    try:
        current_time = now or datetime.now(timezone.utc)
        age_hours = (current_time - datetime.fromisoformat(analyzed_at)).total_seconds() / 3600
    except Exception:
        return None
    if age_hours > max_age_hours:
        return None
    return state.get("market_impact", {}).get(name)


def is_macro_fetch_time(state, macro_hours, now, window_minutes=20):
    today_key = now.strftime("%Y-%m-%d")
    now_minutes = now.hour * 60 + now.minute
    for window_name, (hour, minute) in macro_hours.items():
        elapsed = (now_minutes - (hour * 60 + minute)) % (24 * 60)
        if 0 <= elapsed < window_minutes:
            return state.get("last_run", {}).get(window_name) != today_key
    return False
