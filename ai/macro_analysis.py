"""Prompt construction and response parsing for macro-news interpretation.

The module is independent from RSS fetching, persistence, notifications, and
trading decisions. Callers inject the AI provider, market universe, and logger.
"""
import json
import re


def build_macro_analysis_prompt(events, markets):
    """Build the existing evidence-only prompt from at most 60 source events."""
    if not events:
        return None
    lines = []
    for event in events[:60]:
        title = event.get("title", "")
        description = (event.get("description") or "")[:160]
        source = event.get("source", "?")
        if not title:
            continue
        lines.append(
            f"- [{source}] {title}"
            + (f" — {description}" if description else "")
        )
    if not lines:
        return None
    events_text = "\n".join(lines)
    markets_list = ", ".join(markets)
    return f"""Przeanalizuj poniższe RZECZYWISTE newsy/odczyty makroekonomiczne (z RSS Trading Economics i Investing.com) pod kątem wpływu na rynki finansowe. Nie wymyślaj dodatkowych danych - bazuj wyłącznie na podanych.

Newsy/odczyty:
{events_text}

Rynki do oceny (uwzględnij WSZYSTKIE, nawet z impact="low"/sentiment=0 jeśli brak istotnego wpływu): {markets_list}

Odpowiedz WYŁĄCZNIE w JSON, bez żadnego dodatkowego tekstu:
{{
  "top5": [{{"event": <string>, "country": <string, "?" jeśli nieznany>, "reasoning": <string po polsku>}}],
  "market_impact": {{
     "<dokładna nazwa rynku z listy>": {{"sentiment": <-1 do 1>, "impact": "low"/"medium"/"high"}}
  }},
  "summary": <2-3 zdania po polsku>
}}"""


def analyze_macro_with_ai(events, markets, call_ai, logger):
    """Interpret supplied RSS events and return parsed JSON, or None."""
    prompt = build_macro_analysis_prompt(events, markets)
    if prompt is None:
        return None
    result = call_ai(
        "Analityk makroekonomiczny rynków finansowych. Odpowiadaj tylko JSON, bazuj wyłącznie na podanych danych.",
        prompt,
        max_tokens=1200,
        operation="macro",
    )
    if not result:
        return None
    json_match = re.search(r"\{.*\}", result, re.DOTALL)
    if not json_match:
        return None
    try:
        return json.loads(json_match.group())
    except json.JSONDecodeError as exc:
        logger.warning(f"Nie udało się sparsować JSON analizy makro: {exc}")
        return None
