"""Independent, pre-outcome AI observer and deterministic-selector comparison.

Research only: this module cannot execute orders, modify strategies, or access
trade outcomes. The evaluator is injected so tests can use a frozen fixture.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

import requests

PROMPT_VERSION = "ai-observer-v1"
ALLOWED_DECISIONS = frozenset({"SELECT", "REJECT", "ABSTAIN"})
OUTCOME_KEYS = frozenset({
    "outcome", "outcomes", "pnl", "profit", "loss", "realized_pnl",
    "realized_return", "return_r", "net_r", "gross_r", "trade_result",
    "win", "won", "is_win", "exit_price", "exit_timestamp",
})
SYSTEM_PROMPT = """You are an independent trading-signal research observer.
Evaluate only the supplied point-in-time signal and context. You must not infer
or invent missing data. Do not execute, alter, or create trades or strategies.
Return one JSON object with decision (SELECT, REJECT, or ABSTAIN), score
(0..1), confidence (0..1), reasoning (array of concise strings), and
risk_flags (array of strings). Prefer ABSTAIN when evidence is incomplete.
The input contains no trade outcome; never request or infer one."""


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _strip_outcomes(value: object, *, reject: bool, path: str = "$") -> object:
    if isinstance(value, Mapping):
        cleaned = {}
        for key, item in value.items():
            normalized = str(key).strip().lower()
            if normalized in OUTCOME_KEYS:
                if reject:
                    raise ValueError(f"post-outcome field is forbidden at {path}.{key}")
                continue
            cleaned[str(key)] = _strip_outcomes(item, reject=reject, path=f"{path}.{key}")
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_strip_outcomes(item, reject=reject, path=f"{path}[{i}]")
                for i, item in enumerate(value)]
    if isinstance(value, float) and not __import__("math").isfinite(value):
        raise ValueError(f"non-finite number at {path}")
    return value


def sanitize_pre_outcome_signal(signal: Mapping, *, reject_outcome_fields: bool = False) -> dict:
    """Return a JSON-safe signal with post-outcome fields recursively removed."""
    if not isinstance(signal, Mapping):
        raise TypeError("signal must be a mapping")
    clean = _strip_outcomes(signal, reject=reject_outcome_fields)
    if not isinstance(clean, dict):
        raise ValueError("signal must be a JSON object")
    required = ("signal_id", "instrument", "timestamp")
    missing = [key for key in required if not clean.get(key)]
    if missing:
        raise ValueError(f"signal missing required fields: {', '.join(missing)}")
    _canonical(clean)  # Reject non-JSON values before any evaluator is called.
    return clean


class MistralJSONEvaluator:
    """Small, explicit Mistral adapter; no network call occurs at import time."""

    def __init__(self, api_key: str, model: str = "mistral-small-2506", timeout: int = 20):
        if not api_key:
            raise ValueError("MISTRAL_API_KEY is required")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def __call__(self, payload: Mapping) -> dict:
        response = requests.post(
            "https://api.mistral.ai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            json={
                "model": self.model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(payload, sort_keys=True,
                                                           ensure_ascii=False)},
                ],
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        body = response.json()
        content = body["choices"][0]["message"]["content"]
        result = json.loads(content)
        result["model"] = body.get("model", self.model)
        return result


class AIObserver:
    """Evaluate a single pre-outcome signal and optionally append an audit record."""

    def __init__(self, evaluator: Callable[[Mapping], Mapping], *,
                 model: str, prompt_version: str = PROMPT_VERSION,
                 audit_log: "AppendOnlyAuditLog | None" = None):
        if not callable(evaluator):
            raise TypeError("evaluator must be callable")
        if not model or not prompt_version:
            raise ValueError("model and prompt_version are required")
        self.evaluator = evaluator
        self.model = model
        self.prompt_version = prompt_version
        self.audit_log = audit_log

    def evaluate(self, signal: Mapping) -> dict:
        clean = sanitize_pre_outcome_signal(signal)
        input_hash = hashlib.sha256(_canonical(clean)).hexdigest()
        payload = {
            "prompt_version": self.prompt_version,
            "signal": clean,
            "output_schema": {
                "decision": sorted(ALLOWED_DECISIONS),
                "score": "number in [0,1]",
                "confidence": "number in [0,1]",
                "reasoning": "array of strings",
                "risk_flags": "array of strings",
            },
        }
        raw = self.evaluator(payload)
        if not isinstance(raw, Mapping):
            raise ValueError("AI evaluator must return an object")
        decision = str(raw.get("decision", "")).upper()
        if decision not in ALLOWED_DECISIONS:
            raise ValueError(f"invalid AI decision: {decision!r}")
        score = _unit_interval(raw.get("score"), "score")
        confidence = _unit_interval(raw.get("confidence"), "confidence")
        reasoning = raw.get("reasoning", [])
        risk_flags = raw.get("risk_flags", [])
        if not isinstance(reasoning, list) or not all(isinstance(x, str) for x in reasoning):
            raise ValueError("reasoning must be an array of strings")
        if not isinstance(risk_flags, list) or not all(isinstance(x, str) for x in risk_flags):
            raise ValueError("risk_flags must be an array of strings")
        result = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "signal_id": str(clean["signal_id"]),
            "instrument": str(clean["instrument"]),
            "signal_timestamp": str(clean["timestamp"]),
            "model": str(raw.get("model") or self.model),
            "prompt_version": self.prompt_version,
            "input_sha256": input_hash,
            "ai_decision": decision,
            "ai_score": score,
            "ai_confidence": confidence,
            "reasoning": reasoning[:12],
            "risk_flags": risk_flags[:12],
            "deterministic_decision": _deterministic_decision(clean),
            "execution_enabled": False,
            "strategy_mutation_enabled": False,
            "cost_mode": "disabled",
            "costs_complete": False,
        }
        if self.audit_log is not None:
            result = self.audit_log.append(result)
        return result


def _unit_interval(value: object, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number in [0,1]") from None
    if not 0 <= number <= 1 or number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be a finite number in [0,1]")
    return number


def _deterministic_decision(signal: Mapping) -> str:
    decision = signal.get("deterministic", {}).get("decision", "NO_STRATEGY")
    return "SELECT" if str(decision).upper() in {"SELECTED", "SELECT"} else "ABSTAIN"


class AppendOnlyAuditLog:
    """Hash-chained JSONL audit log. Existing records are never rewritten."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def verify(self) -> dict:
        previous = "0" * 64
        count = 0
        if not self.path.exists():
            return {"valid": True, "records": 0, "last_hash": previous}
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                for line_number, line in enumerate(handle, 1):
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    claimed = record.pop("record_hash")
                    if record.get("previous_hash") != previous:
                        return {"valid": False, "records": count,
                                "line": line_number, "reason": "previous_hash_mismatch"}
                    actual = hashlib.sha256(_canonical(record)).hexdigest()
                    if claimed != actual:
                        return {"valid": False, "records": count,
                                "line": line_number, "reason": "record_hash_mismatch"}
                    previous = claimed
                    count += 1
        except (OSError, ValueError, KeyError, TypeError):
            return {"valid": False, "records": count, "reason": "invalid_json_or_hash"}
        return {"valid": True, "records": count, "last_hash": previous}

    def append(self, record: Mapping) -> dict:
        status = self.verify()
        if not status["valid"]:
            raise ValueError("audit log integrity check failed; refusing to append")
        payload = dict(record)
        payload["previous_hash"] = status["last_hash"]
        payload["record_hash"] = hashlib.sha256(_canonical(payload)).hexdigest()
        # Exclusive create/append mode; this log is not a mutable state store.
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return payload


def compare_selections(records: list[Mapping]) -> dict:
    """Compare AI and deterministic decisions on one identical, unique signal batch."""
    if not isinstance(records, list):
        raise TypeError("records must be a list")
    ids = []
    disagreements = []
    ai_selected = deterministic_selected = 0
    for item in records:
        signal_id = str(item.get("signal_id", ""))
        if not signal_id or signal_id in ids:
            raise ValueError("every comparison record needs a unique signal_id")
        ids.append(signal_id)
        deterministic = str(item.get("deterministic_decision", "ABSTAIN")).upper()
        ai = str(item.get("ai_decision", "ABSTAIN")).upper()
        if deterministic not in {"SELECT", "ABSTAIN"} or ai not in ALLOWED_DECISIONS:
            raise ValueError(f"invalid comparison decision for {signal_id}")
        deterministic_selected += deterministic == "SELECT"
        ai_selected += ai == "SELECT"
        if deterministic != ("SELECT" if ai == "SELECT" else "ABSTAIN"):
            disagreements.append({
                "signal_id": signal_id,
                "deterministic_decision": deterministic,
                "ai_decision": ai,
                "ai_score": item.get("ai_score"),
            })
    count = len(records)
    return {
        "n_signals": count,
        "deterministic_selected": deterministic_selected,
        "ai_selected": ai_selected,
        "agreement_rate": (count - len(disagreements)) / count if count else None,
        "disagreements": disagreements,
        "cost_mode": "disabled",
        "costs_complete": False,
        "deployment_eligible": False,
        "execution_enabled": False,
        "strategy_mutation_enabled": False,
    }


def mistral_evaluator_from_env() -> MistralJSONEvaluator:
    return MistralJSONEvaluator(
        os.environ.get("MISTRAL_API_KEY", ""),
        model=os.environ.get("AI_OBSERVER_MODEL", "mistral-small-2506"),
    )
