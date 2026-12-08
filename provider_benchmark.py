"""Aggregate paired, pre-outcome provider benchmark results without declaring a winner."""
from itertools import combinations

VALID_DECISIONS = {"SELECT", "REJECT", "ABSTAIN"}


def compare_provider_results(results):
    if not isinstance(results, list):
        raise TypeError("results must be a list")
    seen = set()
    grouped = {}
    for row in results:
        provider = str(row.get("provider", "")).strip()
        signal_id = str(row.get("signal_id", "")).strip()
        if not provider or not signal_id:
            raise ValueError("each result requires provider and signal_id")
        key = (provider, signal_id)
        if key in seen:
            raise ValueError("duplicate provider/signal_id result")
        seen.add(key)
        grouped.setdefault(provider, {})[signal_id] = row

    provider_metrics = {}
    for provider, rows in sorted(grouped.items()):
        latencies = []
        total_tokens = 0
        successful = schema_valid = errors = 0
        decisions = {"SELECT": 0, "REJECT": 0, "ABSTAIN": 0}
        for row in rows.values():
            if row.get("status") == "ok":
                successful += 1
            else:
                errors += 1
            if row.get("schema_valid") is True:
                schema_valid += 1
                decision = str(row.get("decision", "")).upper()
                if decision in VALID_DECISIONS:
                    decisions[decision] += 1
            try:
                total_tokens += max(0, int(row.get("total_tokens", 0) or 0))
            except (TypeError, ValueError):
                pass
            try:
                if row.get("latency_ms") is not None:
                    latencies.append(max(0.0, float(row["latency_ms"])))
            except (TypeError, ValueError):
                pass
        provider_metrics[provider] = {
            "attempted": len(rows),
            "successful": successful,
            "errors": errors,
            "schema_valid": schema_valid,
            "schema_valid_rate": schema_valid / len(rows) if rows else None,
            "average_latency_ms": sum(latencies) / len(latencies) if latencies else None,
            "total_tokens": total_tokens,
            "decision_counts": decisions,
        }

    pairwise = []
    for provider_a, provider_b in combinations(sorted(grouped), 2):
        a, b = grouped[provider_a], grouped[provider_b]
        common = sorted(set(a) & set(b))
        comparable = [
            sid for sid in common
            if a[sid].get("status") == "ok" and b[sid].get("status") == "ok"
            and a[sid].get("schema_valid") is True and b[sid].get("schema_valid") is True
            and str(a[sid].get("decision", "")).upper() in VALID_DECISIONS
            and str(b[sid].get("decision", "")).upper() in VALID_DECISIONS
        ]
        disagreements = [
            {"signal_id": sid,
             "decision_a": str(a[sid]["decision"]).upper(),
             "decision_b": str(b[sid]["decision"]).upper()}
            for sid in comparable
            if str(a[sid]["decision"]).upper() != str(b[sid]["decision"]).upper()
        ]
        pairwise.append({
            "provider_a": provider_a, "provider_b": provider_b,
            "n_compared": len(comparable),
            "agreement_rate": (len(comparable) - len(disagreements)) / len(comparable)
                if comparable else None,
            "disagreements": disagreements,
        })

    return {
        "n_results": len(results),
        "providers": provider_metrics,
        "pairwise_agreement": pairwise,
        "quality_winner": None,
        "quality_winner_note": "Unlabeled fixtures measure schema, latency, usage and agreement only; they do not establish predictive quality.",
        "cost_mode": "disabled",
        "costs_complete": False,
        "deployment_eligible": False,
        "execution_enabled": False,
        "strategy_mutation_enabled": False,
    }
