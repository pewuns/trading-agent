"""AI-assisted market news headline interpretation."""

import json
import re


def analyze_news_with_ai(articles, market_name, memory_context, *, call_ai, logger):
    """Interpret recent headlines and return a neutral fallback on malformed output."""
    if not articles:
        return {
            "sentiment": 0,
            "impact": "low",
            "direction": "neutral",
            "reasoning": "Brak newsów",
        }

    news_text = "\n".join(
        [f"- {article['title']}" for article in articles[:15]]
    )
    prompt = f"""Przeanalizuj wpływ newsów na {market_name}.

{memory_context}

Nagłówki:
{news_text}

Odpowiedz w JSON:
{{
    "sentiment": <-1 do 1>,
    "impact": <"low"/"medium"/"high">,
    "direction": <"up"/"down"/"neutral">,
    "reasoning": <uzasadnienie po polsku>
}}
"""
    result = call_ai(
        "Analityk rynkowy. Odpowiadaj tylko JSON.",
        prompt,
        max_tokens=400,
        operation="news",
    )
    if result:
        json_match = re.search(r"\{.*\}", result, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group())
            except json.JSONDecodeError as exc:
                logger.warning(
                    f"Nie udało się sparsować JSON z analizy newsów: {exc}"
                )
    return {
        "sentiment": 0,
        "impact": "low",
        "direction": "neutral",
        "reasoning": "",
    }
