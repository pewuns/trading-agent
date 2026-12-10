"""Daily heartbeat delivery and success-only state persistence."""

import json
import os


def send_daily_heartbeat(
    *,
    state_file,
    now,
    timezone,
    now_fn,
    mode,
    markets,
    should_send_notifications,
    format_message,
    send_telegram,
    logger,
):
    """Send at most one confirmed heartbeat per local calendar day."""
    now = now or now_fn(timezone)
    if now.tzinfo is None:
        now = timezone.localize(now)
    local_now = now.astimezone(timezone)
    today = local_now.date().isoformat()
    try:
        with open(state_file, "r", encoding="utf-8") as handle:
            state = json.load(handle)
        if state.get("sent_date") == today:
            return False
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as exc:
        logger.warning(
            f"Nie można odczytać stanu heartbeat ({type(exc).__name__}); ponawiam wysyłkę."
        )

    message = (
        "💓 *Trading Agent — heartbeat*\n\n"
        f"Status: aktywny\nTryb: {mode.value}\n"
        f"Instrumenty skonfigurowane: {len(markets)}\n"
        f"Czas: {local_now.strftime('%Y-%m-%d %H:%M %Z')}"
    )
    if not should_send_notifications() or not send_telegram(
        format_message(message), add_disclaimer=False
    ):
        logger.warning(
            "Heartbeat nie został potwierdzony przez Telegram; kolejna próba nastąpi w następnym cyklu."
        )
        return False
    try:
        temp_file = state_file + ".tmp"
        with open(temp_file, "w", encoding="utf-8") as handle:
            json.dump({"sent_date": today}, handle)
        os.replace(temp_file, state_file)
    except OSError as exc:
        logger.error(f"Nie udało się zapisać stanu heartbeat: {exc}")
        return False
    return True
