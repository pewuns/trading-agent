"""Persistence and freshness helpers for AI chart-analysis state.

The module is deliberately independent from chart scoring and Vision execution.
Callers inject paths, clocks, and loggers so the legacy agent API stays stable.
"""
import json
from datetime import datetime, timezone
import os


def load_chart_ai_state(path, logger):
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
    except Exception as exc:
        logger.warning(f"Nie udało się wczytać {path}: {exc}")
    return {"last_run": None, "markets": {}}


def save_chart_ai_state(state, path, logger):
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2, ensure_ascii=False)
    except Exception as exc:
        logger.error(f"Nie udało się zapisać {path}: {exc}")


def get_cached_chart_ai_analysis(name, state, max_age_hours, now=None):
    """Return a market result only while its analyzed_at timestamp is fresh."""
    entry = state.get("markets", {}).get(name)
    if not entry:
        return None
    try:
        current_time = now or datetime.now(timezone.utc)
        age_hours = (
            current_time - datetime.fromisoformat(entry["analyzed_at"])
        ).total_seconds() / 3600
    except Exception:
        return None
    if age_hours > max_age_hours:
        return None
    return entry.get("result")


def is_chart_ai_fetch_time(state, hour_key):
    """Allow retries during an hour until the complete cycle is recorded."""
    return state.get("last_run") != hour_key


def should_skip_chart_ai_market(state, market_name, hour_key):
    """Skip a market only after a successful analysis in the current hour."""
    entry = state.get("markets", {}).get(market_name, {})
    return entry.get("last_success_hour") == hour_key
