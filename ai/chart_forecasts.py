"""Persistence helpers for evaluating previously emitted Vision forecasts."""

import json
import os
from datetime import datetime, timezone


def evaluate_vision_forecasts(current_prices, forecasts_file, logger, now=None):
    """Evaluate forecasts after 30 minutes without mixing them into trade results."""
    now = now or datetime.now(timezone.utc)
    if not os.path.exists(forecasts_file):
        return

    pending = []
    changed = False
    try:
        with open(forecasts_file, "r", encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]

        for item in rows:
            if item.get("evaluated_at"):
                pending.append(item)
                continue
            try:
                created = datetime.fromisoformat(item["created_at"])
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if (
                    (now - created).total_seconds() < 1800
                    or item["market"] not in current_prices
                ):
                    pending.append(item)
                    continue

                delta = current_prices[item["market"]] - float(item["entry_price"])
                actual = "up" if delta > 0 else "down" if delta < 0 else "neutral"
                item["evaluated_at"] = now.isoformat()
                item["actual_direction"] = actual
                item["correct"] = actual == item.get("prediction_30min")
                changed = True
                pending.append(item)
            except (KeyError, TypeError, ValueError):
                pending.append(item)

        if changed:
            temp = forecasts_file + ".tmp"
            with open(temp, "w", encoding="utf-8") as handle:
                for item in pending:
                    handle.write(json.dumps(item, ensure_ascii=False) + "\\n")
            os.replace(temp, forecasts_file)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(f"Nie udało się rozliczyć prognoz Vision: {exc}")
