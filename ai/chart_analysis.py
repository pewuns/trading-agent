"""Vision interpretation of rendered multi-timeframe market charts."""
import json
import re


def analyze_charts_with_ai(name, data_15m, data_1h, data_1d, render_chart, call_vision, logger):
    """Render the three existing timeframes and parse the Vision response."""
    img_15m = render_chart(data_15m, f"{name} - 15 minut")
    img_1h = render_chart(data_1h, f"{name} - 1 godzina")
    img_1d = render_chart(data_1d, f"{name} - 1 dzień")
    images = [image for image in (img_15m, img_1h, img_1d) if image]
    if not images:
        return None

    prompt = f"""Przeanalizuj załączone wykresy świecowe rynku {name} w interwałach 15 minut, 1 godzina i 1 dzień (w tej kolejności).

Szukaj:
1. Zmiany kierunku trendu (odwrócenia) - czy obecny trend wygląda na wyczerpany/odwracający się?
2. Rozpoznawalnych formacji świecowych (np. młot, spadająca gwiazda, objęcie bessy/hossy, doji) - głównie na wykresie 15-minutowym.
3. Kontynuacji obecnego trendu i przewidywanego kierunku ceny w najbliższe 30 minut.
4. Oceń niezależnie score odwrócenia i kontynuacji trendu (0-100, nie są to skalibrowane prawdopodobieństwa).

Odpowiedz WYŁĄCZNIE w JSON, bez żadnego dodatkowego tekstu:
{{
  "trend_15m": "up"/"down"/"neutral",
  "trend_1h": "up"/"down"/"neutral",
  "trend_1d": "up"/"down"/"neutral",
  "patterns_detected": [<lista nazw formacji po polsku, pusta lista jeśli brak>],
  "reversal_expected": <true/false>,
  "continuation_expected": <true/false>,
  "prediction_30min": "up"/"down"/"neutral",
  "reversal_score": <liczba 0-100>,
  "continuation_score": <liczba 0-100>,
  "confidence": <liczba 0-1>,
  "reasoning": <krótkie uzasadnienie po polsku, 1-2 zdania>
}}"""
    result = call_vision(
        "Jesteś analitykiem technicznym rynków finansowych. Analizujesz wyłącznie to, co widać na "
        "załączonych wykresach świecowych. Odpowiadaj tylko w formacie JSON.",
        prompt,
        images,
        max_tokens=1000,
        operation="vision",
    )
    if not result:
        return None
    json_match = re.search(r"\{.*\}", result, re.DOTALL)
    if not json_match:
        return None
    try:
        parsed = json.loads(json_match.group())
        parsed["confidence"] = max(0.0, min(1.0, float(parsed.get("confidence", 0) or 0)))
        for score_key in ("reversal_score", "continuation_score"):
            parsed[score_key] = max(0.0, min(100.0, float(parsed.get(score_key, 0) or 0)))
        return parsed
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        logger.warning(f"Nie udało się sparsować JSON analizy wykresu ({name}): {exc}")
        return None
