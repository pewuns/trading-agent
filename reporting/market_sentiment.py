"""Dependency-injected morning market sentiment report orchestration."""

import json


def analyze_market_sentiment(
    *,
    state_path,
    now_local,
    now_utc,
    fetch_market_news,
    fetch_macro_data,
    store_macro_events,
    call_groq,
    should_send_notifications,
    send_telegram,
    get_notification_message,
    load_macro_state,
    analyze_macro_with_ai,
    save_macro_state,
    logger,
):
    """Fetch factual morning inputs, generate the brief, and persist success.

    The report is marked sent only after Telegram confirms delivery. Macro
    analysis remains a separate interpretation of the fetched source events.
    """
    today = now_local().strftime("%Y-%m-%d")
    try:
        with open(state_path, "r", encoding="utf-8") as handle:
            report_state = json.load(handle)
    except (OSError, json.JSONDecodeError):
        report_state = {}
    if report_state.get("sent_date") == today:
        logger.info("Poranny raport został już dziś wysłany.")
        return

    market_names = [
        "S&P500", "NASDAQ", "DAX", "FTSE100", "EUR/USD", "GBP/USD",
        "USD/JPY", "GOLD", "OIL WTI", "BITCOIN", "ETHEREUM",
    ]
    articles = []
    for name in market_names:
        articles.extend(fetch_market_news(name)[:3])
    events = fetch_macro_data()
    if events:
        store_macro_events(events)
    unique = {}
    for item in articles:
        title = item.get("title", "").strip()
        if title:
            unique[title.lower()] = item
    news = list(unique.values())[:35]
    if not news and not events:
        logger.warning("Poranny raport pominięty: brak aktualnych newsów i danych makro.")
        return

    facts = []
    for item in news:
        facts.append(
            f"[NEWS/{item.get('source', 'RSS')}] {item.get('title')} "
            f"({item.get('published', item.get('pub_date', 'data niepodana'))})"
        )
    for item in events[:35]:
        title = item.get("title", "")
        if title:
            facts.append(
                f"[MAKRO/{item.get('source', 'RSS')}] {title} — "
                f"{(item.get('description') or '')[:180]}"
            )
    prompt = (
        "Przygotuj po polsku zwięzły poranny brief rynkowy. Oceniaj indeksy USA "
        "i Europy, główne waluty, złoto, ropę i krypto tylko w zakresie, w jakim "
        "dostarczone nagłówki zawierają informacje. Oddziel sekcję FAKTY "
        "(wyłącznie informacje z wejścia) od sekcji INTERPRETACJA (wnioski, "
        "z zaznaczeniem niepewności). Wskaż potencjalne wydarzenia ryzyka i co "
        "warto obserwować. Nie dopisuj cen, dat, wyników ani wydarzeń, których "
        "nie ma w danych. Gdy brak informacji o rynku, napisz to wprost.\n\n"
    ) + "\n".join(facts)
    result = call_groq(
        "Analityk rynkowy. Nie halucynuj faktów; oddziel dane źródłowe od interpretacji.",
        prompt,
        max_tokens=700,
    )
    if not result:
        logger.warning("Groq nie zwrócił raportu porannego; ponowię próbę w kolejnym cyklu.")
        return
    message = "🌅 *PORANNY RAPORT RYNKOWY — 07:00*\n\n" + result
    if not should_send_notifications() or not send_telegram(
        get_notification_message(message), add_disclaimer=False
    ):
        logger.warning("Nie potwierdzono wysyłki porannego raportu; ponowię próbę.")
        return

    with open(state_path, "w", encoding="utf-8") as handle:
        json.dump(
            {"sent_date": today, "sent_at": now_utc().isoformat()},
            handle,
        )

    # The macro cache is shared with hourly analysis. Mark this fetch as done.
    if events:
        macro_state = load_macro_state()
        macro_state.setdefault("last_run", {})["morning"] = today
        macro_state["analyzed_at"] = now_utc().isoformat()
        analysis = analyze_macro_with_ai(events)
        if analysis:
            macro_state["market_impact"] = analysis.get("market_impact", {})
        save_macro_state(macro_state)
