"""Near-miss audit recording, daily summaries and notification composition."""

import json
import os


def record_near_miss_attempt(
    *,
    name,
    stage,
    reason,
    long_conf=None,
    short_conf=None,
    direction=None,
    confidence=None,
    threshold=None,
    entry=None,
    atr=None,
    features=None,
    price_source=None,
    regime=None,
    near_miss_log_file,
    daily_scores_cache_file,
    now_utc,
    now_local,
    timezone,
    logger,
    tracker=None,
    tracker_factory=None,
):
    """Append the scoring audit, optionally queue a sample and update daily maxima."""
    record = {
        "timestamp": now_utc.isoformat(),
        "name": name,
        "stage": stage,
        "reason": reason,
        "long_conf": long_conf,
        "short_conf": short_conf,
        "direction": direction,
        "confidence": confidence,
        "threshold": threshold,
        "regime": regime,
        "price_source": price_source,
    }
    try:
        with open(near_miss_log_file, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.error(f"Nie udało się zapisać do {near_miss_log_file}: {exc}")

    if (
        stage == "scored"
        and reason == "ponizej progu"
        and entry
        and atr
        and features is not None
    ):
        (tracker or tracker_factory()).add(
            name, direction, confidence, entry, atr, features
        )

    if stage == "scored" and confidence is not None:
        update_daily_scores_cache(
            name,
            confidence,
            direction,
            threshold,
            cache_file=daily_scores_cache_file,
            now=now_local,
            timezone=timezone,
            logger=logger,
        )
    return record


def update_daily_scores_cache(
    market_name,
    conf,
    direction,
    threshold=None,
    *,
    cache_file,
    now,
    timezone,
    logger,
):
    """Persist only the highest confidence observed per market on the local date."""
    today = now.astimezone(timezone).strftime("%Y-%m-%d")
    cache = {"date": today, "scores": {}}
    if os.path.exists(cache_file):
        try:
            with open(cache_file, "r", encoding="utf-8") as handle:
                data = json.load(handle)
                if data.get("date") == today:
                    cache = data
        except Exception:
            pass

    current = cache["scores"].get(
        market_name, {"confidence": 0.0, "direction": "NONE"}
    )
    if conf >= current["confidence"]:
        cache["scores"][market_name] = {
            "confidence": conf,
            "direction": direction or "NONE",
            "threshold": threshold,
        }
    try:
        with open(cache_file, "w", encoding="utf-8") as handle:
            json.dump(cache, handle, indent=2, ensure_ascii=False)
    except Exception as exc:
        logger.error(f"Nie udało się zapisać {cache_file}: {exc}")


def build_daily_near_miss_summary(*, cache_file, now, timezone, logger):
    """Return the three highest-confidence markets recorded on the local date."""
    today = now.astimezone(timezone).strftime("%Y-%m-%d")
    if not os.path.exists(cache_file):
        return []
    try:
        with open(cache_file, "r", encoding="utf-8") as handle:
            cache = json.load(handle)
    except Exception as exc:
        logger.warning(f"Nie udało się wczytać {cache_file}: {exc}")
        return []
    if cache.get("date") != today:
        return []
    ranked = sorted(
        (
            {"name": name, **data}
            for name, data in cache.get("scores", {}).items()
        ),
        key=lambda row: row["confidence"],
        reverse=True,
    )
    return ranked[:3]


def send_daily_near_miss_report(
    *,
    should_send_notifications,
    build_summary,
    confidence_threshold,
    get_notification_message,
    send_telegram,
):
    """Compose and send the daily near-threshold summary when notifications are enabled."""
    if not should_send_notifications():
        return
    top3 = build_summary()
    if not top3:
        return
    message = (
        "📍 *NAJBLIŻEJ PROGU DZIŚ*\n\n"
        "_Żaden z poniższych nie osiągnął progu wysyłki, ale były najbliżej:_\n\n"
    )
    for index, row in enumerate(top3, 1):
        threshold = row.get("threshold")
        threshold_text = (
            f"{threshold:.0%}"
            if threshold is not None
            else f"{confidence_threshold:.0%}"
        )
        message += (
            f"{index}. {row['name']} ({row.get('direction', '?')}) - "
            f"{row['confidence']:.0%} (próg: {threshold_text})\n"
        )
    send_telegram(
        get_notification_message(message),
        add_disclaimer=False,
    )
