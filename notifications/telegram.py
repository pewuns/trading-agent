"""Telegram message delivery with injected runtime dependencies."""

import requests


def send_telegram(
    message,
    *,
    token,
    chat_id,
    disclaimer,
    http_post,
    logger,
    add_disclaimer=True,
):
    if not token or not chat_id:
        logger.error(
            "Telegram: brak TELEGRAM_TOKEN lub TELEGRAM_CHAT_ID; wiadomość nie została wysłana."
        )
        return False
    if add_disclaimer:
        message = message + disclaimer
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "Markdown",
        }
        response = http_post(url, json_payload=payload, timeout=10, retries=3)
        if response is None:
            logger.error("Telegram: brak poprawnej odpowiedzi HTTP.")
            return False
        try:
            result = response.json()
        except (ValueError, requests.RequestException) as exc:
            logger.error(
                f"Telegram: nie można odczytać JSON ({type(exc).__name__})."
            )
            return False
        if not isinstance(result, dict) or result.get("ok") is not True:
            description = (
                result.get("description", "brak opisu")
                if isinstance(result, dict)
                else "nieprawidłowa odpowiedź API"
            )
            logger.error(f"Telegram API odrzuciło wiadomość: {description}")
            return False
        logger.info("Telegram: wiadomość została zaakceptowana przez API.")
        return True
    except Exception as exc:
        logger.error(f"Błąd Telegram: {type(exc).__name__}: {exc}")
        return False
