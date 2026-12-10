"""Run identical frozen pre-outcome fixtures independently through each AI provider."""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_observer import (
    ALLOWED_DECISIONS, PROMPT_VERSION, RoutedJSONEvaluator,
    sanitize_pre_outcome_signal,
)
from data.api_usage import APIUsageMonitor
from provider_controls import RateLimitManager, TokenBudgetManager
from provider_router import ProviderRouter
from provider_benchmark import compare_provider_results


def _valid_response(result):
    if not isinstance(result, dict):
        return False
    if str(result.get("decision", "")).upper() not in ALLOWED_DECISIONS:
        return False
    try:
        score = float(result["score"])
        confidence = float(result["confidence"])
    except (KeyError, TypeError, ValueError):
        return False
    if not (0 <= score <= 1 and 0 <= confidence <= 1):
        return False
    reasoning, flags = result.get("reasoning"), result.get("risk_flags")
    return (isinstance(reasoning, list) and all(isinstance(x, str) for x in reasoning)
            and isinstance(flags, list) and all(isinstance(x, str) for x in flags))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signals", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--usage-file", default=os.environ.get("API_USAGE_FILE", "provider_benchmark_usage.json"))
    parser.add_argument("--providers", nargs="+", choices=("mistral", "groq"), default=("mistral", "groq"))
    args = parser.parse_args()

    signals = [
        sanitize_pre_outcome_signal(json.loads(line))
        for line in Path(args.signals).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    usage = APIUsageMonitor(args.usage_file)
    keys = {"mistral": os.environ.get("MISTRAL_API_KEY", ""),
            "groq": os.environ.get("GROQ_API_KEY", "")}
    models = {"mistral": os.environ.get("AI_OBSERVER_MODEL", "mistral-small-2506"),
              "groq": os.environ.get("AI_OBSERVER_GROQ_MODEL", "openai/gpt-oss-120b")}
    results = []

    for provider in args.providers:
        if not keys[provider]:
            for signal in signals:
                results.append({"provider": provider, "signal_id": str(signal["signal_id"]),
                                "status": "error", "schema_valid": False,
                                "error": "provider_key_missing"})
            continue
        router = ProviderRouter(
            RateLimitManager(usage), TokenBudgetManager(usage),
            operation_order={"ai_benchmark": [provider]},
        )
        evaluator = RoutedJSONEvaluator(
            keys, models, router, usage, operation="ai_benchmark"
        )
        for signal in signals:
            payload = {
                "prompt_version": PROMPT_VERSION,
                "signal": signal,
                "output_schema": {
                    "decision": sorted(ALLOWED_DECISIONS), "score": "number in [0,1]",
                    "confidence": "number in [0,1]", "reasoning": "array of strings",
                    "risk_flags": "array of strings",
                },
            }
            started = time.monotonic()
            try:
                result = evaluator(payload)
                latency_ms = (time.monotonic() - started) * 1000
                valid = _valid_response(result)
                results.append({
                    "provider": provider, "signal_id": str(signal["signal_id"]),
                    "status": "ok" if valid else "schema_invalid",
                    "schema_valid": valid,
                    "decision": str(result.get("decision", "")).upper() if valid else None,
                    "score": result.get("score") if valid else None,
                    "confidence": result.get("confidence") if valid else None,
                    "model": result.get("model"), "latency_ms": latency_ms,
                    "prompt_tokens": result.get("usage", {}).get("prompt_tokens", 0),
                    "completion_tokens": result.get("usage", {}).get("completion_tokens", 0),
                    "total_tokens": result.get("usage", {}).get("total_tokens", 0),
                })
            except Exception as error:
                results.append({
                    "provider": provider, "signal_id": str(signal["signal_id"]),
                    "status": "error", "schema_valid": False,
                    "error": type(error).__name__,
                    "latency_ms": (time.monotonic() - started) * 1000,
                })

    report = compare_provider_results(results)
    report["prompt_version"] = PROMPT_VERSION
    report["input_signal_ids"] = [str(signal["signal_id"]) for signal in signals]
    report["input_count"] = len(signals)
    report["usage_ledger"] = args.usage_file
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"report": report, "results": results},
                                 ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
