"""Build a conservative, point-in-time dataset for trading-model evaluation.

This exporter never guesses joins between legacy signal keys and outcome rows.
It writes a reviewable dataset; it does not modify model weights or live state.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"
VALID_OUTCOMES = {"win", "loss", "timeout"}
VALID_DIRECTIONS = {"LONG", "SHORT"}


def _read_json(path: str | Path, default: Any) -> Any:
    path = Path(path)
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _read_jsonl(path: str | Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                rows.append(value)
    return rows


def _finite_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _optional_finite(value: Any) -> float | None:
    return float(value) if _finite_number(value) else None


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _valid_features(value: Any) -> bool:
    return (isinstance(value, dict) and bool(value)
            and all(isinstance(k, str) and k and _finite_number(v)
                    for k, v in value.items()))


def _stable_id(source: str, source_key: str, observed_at: str) -> str:
    raw = f"{source}|{source_key}|{observed_at}".encode("utf-8")
    return f"legacy:{hashlib.sha256(raw).hexdigest()[:24]}"


def _candidate_records(signals_history: dict, shadow_trades: list,
                       learning_events: list) -> tuple[list[dict], dict]:
    candidates = []
    source_counts = Counter()

    for key, record in (signals_history or {}).items():
        if isinstance(record, dict):
            source_counts["signals_history"] += 1
            candidates.append(("signals_history", str(key), record))

    for index, record in enumerate(shadow_trades or []):
        if isinstance(record, dict):
            source_counts["shadow_trades"] += 1
            # Outcome summaries in this legacy file do not contain a feature
            # vector or stable signal id. Do not join by signal_key alone.
            candidates.append(("shadow_trades", str(record.get("signal_id") or
                               f"row-{index}"), record))

    # The event ledger is the preferred join source when both lifecycle events
    # exist and share an exact signal_id.
    grouped = defaultdict(dict)
    for event in learning_events or []:
        if not isinstance(event, dict):
            continue
        signal_id = event.get("signal_id")
        event_type = event.get("event")
        if signal_id and event_type in {"signal_created", "outcome_resolved"}:
            grouped[str(signal_id)][event_type] = event
    for signal_id, pair in grouped.items():
        if "signal_created" not in pair or "outcome_resolved" not in pair:
            continue
        source_counts["learning_events_joined"] += 1
        created = pair["signal_created"]
        resolved = pair["outcome_resolved"]
        payload = dict(created.get("payload") or {})
        outcome_payload = resolved.get("payload") or {}
        payload.update({k: v for k, v in outcome_payload.items()
                        if k in {"outcome", "r_multiple", "net_r", "exit_price", "closed_at"}})
        payload.setdefault("timestamp", created.get("timestamp"))
        payload.setdefault("closed_at", resolved.get("timestamp"))
        payload["signal_id"] = signal_id
        candidates.append(("learning_events", signal_id, payload))

    return candidates, dict(source_counts)


def build_controlled_dataset(signals_history: dict | None = None,
                             shadow_trades: list | None = None,
                             learning_events: list | None = None) -> tuple[list[dict], dict]:
    candidates, source_counts = _candidate_records(
        signals_history or {}, shadow_trades or [], learning_events or [])
    rows = []
    excluded = Counter()
    seen = set()

    for source, source_key, record in candidates:
        outcome = str(record.get("outcome", "")).lower()
        if outcome not in VALID_OUTCOMES or record.get("status") == "open":
            excluded["not_closed"] += 1
            continue

        features = record.get("features")
        if not _valid_features(features):
            excluded["missing_features"] += 1
            continue

        direction = str(record.get("direction", "")).upper()
        if direction not in VALID_DIRECTIONS:
            excluded["invalid_direction"] += 1
            continue

        reported_r = record.get("net_r") if _finite_number(record.get("net_r")) else record.get("r_multiple")
        if not _finite_number(reported_r):
            excluded["invalid_r_multiple"] += 1
            continue
        if ((outcome == "win" and float(reported_r) <= 0)
                or (outcome == "loss" and float(reported_r) >= 0)):
            excluded["outcome_r_sign_conflict"] += 1
            continue

        observed_raw = record.get("timestamp") or record.get("created_at")
        outcome_raw = record.get("closed_at") or record.get("outcome_timestamp")
        observed_dt = _parse_time(observed_raw)
        outcome_dt = _parse_time(outcome_raw)
        if observed_dt is None or outcome_dt is None or outcome_dt <= observed_dt:
            excluded["invalid_time_order"] += 1
            continue

        sample_id = str(record.get("signal_id") or
                        _stable_id(source, source_key, str(observed_raw)))
        if sample_id in seen:
            excluded["duplicate_sample_id"] += 1
            continue
        seen.add(sample_id)

        entry = record.get("entry")
        support = record.get("support")
        resistance = record.get("resistance")
        support_ok = _finite_number(support)
        resistance_ok = _finite_number(resistance)
        entry_ok = _finite_number(entry)

        commission = record.get("commission")
        slippage = record.get("slippage")
        financing = record.get("financing")
        spread_value = record.get("spread_value")
        spread_verified = record.get("spread_verified") is True and _finite_number(spread_value)
        costs_verified = (record.get("costs_verified") is True and spread_verified
                          and all(_finite_number(v) for v in
                                  (commission, slippage, financing)))
        net_r = record.get("net_r") if costs_verified and _finite_number(record.get("net_r")) else None
        target = None
        if net_r is not None and abs(float(net_r)) >= 0.10:
            target = (float(net_r) > 0) if direction == "LONG" else (float(net_r) < 0)

        exclusion_reasons = []
        if not costs_verified:
            exclusion_reasons.append("broker_costs_not_fully_verified")
        if net_r is None:
            exclusion_reasons.append("verified_net_r_unavailable")
        warnings = []
        if abs(float(reported_r)) > 5.0:
            warnings.append("reported_r_multiple_abs_gt_5_review_for_gap_or_risk_distance")

        row = {
            "schema_version": SCHEMA_VERSION,
            "sample_id": sample_id,
            "source": source,
            "source_record_key": source_key,
            "market": record.get("name") or record.get("market"),
            "direction": direction,
            "observed_at": observed_dt.isoformat(),
            "outcome_at": outcome_dt.isoformat(),
            "entry_price": float(entry) if entry_ok else None,
            "exit_price": record.get("closed_price") if _finite_number(record.get("closed_price")) else (
                record.get("exit_price") if _finite_number(record.get("exit_price")) else None),
            "outcome": outcome,
            "reported_r_multiple": float(reported_r),
            "net_r": float(net_r) if net_r is not None else None,
            "directional_target": target,
            "features": dict(features),
            "support_resistance": {
                "support_price": float(support) if support_ok else None,
                "resistance_price": float(resistance) if resistance_ok else None,
                "support_distance_price": float(entry) - float(support) if entry_ok and support_ok else None,
                "resistance_distance_price": float(resistance) - float(entry) if entry_ok and resistance_ok else None,
                "support_distance_atr": _optional_finite(record.get("support_distance_atr", features.get("support_distance_atr"))),
                "resistance_distance_atr": _optional_finite(record.get("resistance_distance_atr", features.get("resistance_distance_atr"))),
                "support_strength": _optional_finite(record.get("support_strength", features.get("support_strength"))),
                "resistance_strength": _optional_finite(record.get("resistance_strength", features.get("resistance_strength"))),
                "support_touch_count": _optional_finite(record.get("support_touch_count", features.get("support_touch_count"))),
                "resistance_touch_count": _optional_finite(record.get("resistance_touch_count", features.get("resistance_touch_count"))),
                "multi_timeframe_alignment": record.get("multi_timeframe_alignment", features.get("multi_timeframe_alignment")),
                "price_behavior": record.get("price_behavior", features.get("price_behavior")),
            },
            "costs": {
                "spread_estimate": record.get("spread_value") if _finite_number(record.get("spread_value")) else None,
                "spread_source": record.get("spread_source"),
                "spread_verified": spread_verified,
                "commission": float(commission) if _finite_number(commission) else None,
                "slippage": float(slippage) if _finite_number(slippage) else None,
                "financing": float(financing) if _finite_number(financing) else None,
                "fully_verified": costs_verified,
            },
            "quality": {
                "has_point_in_time_features": True,
                "valid_time_order": True,
                "training_eligible": costs_verified and net_r is not None and target is not None,
                "exclusion_reasons": exclusion_reasons,
                "warnings": warnings,
            },
        }
        rows.append(row)

    rows.sort(key=lambda row: (row["observed_at"], row["sample_id"]))
    audit = {
        "schema_version": SCHEMA_VERSION,
        "source_record_counts": source_counts,
        "candidate_rows": len(candidates),
        "accepted_rows": len(rows),
        "training_eligible_rows": sum(row["quality"]["training_eligible"] for row in rows),
        "excluded": dict(excluded),
        "unique_sample_ids": len({row["sample_id"] for row in rows}),
        "cost_coverage": {
            "fully_verified_rows": sum(row["costs"]["fully_verified"] for row in rows),
            "spread_estimate_rows": sum(row["costs"]["spread_estimate"] is not None for row in rows),
            "spread_verified_rows": sum(row["costs"]["spread_verified"] for row in rows),
            "reported_r_abs_gt_5_rows": sum(bool(row["quality"]["warnings"]) for row in rows),
        },
        "notes": [
            "Legacy shadow_trades summaries are not joined to feature_store by signal_key; that key is not unique per trade.",
            "reported_r_multiple is retained for audit only; it is not treated as verified net R.",
            "Training eligibility requires explicit verification of spread, commission, slippage and financing, plus an explicit net_r.",
            "Reported absolute R above 5 is retained but flagged for manual review; it may reflect gaps or an inconsistent risk-distance denominator.",
            "Support/resistance fields are point-in-time snapshots; advanced strength and ATR-normalized fields are reserved and null until calculated at signal time.",
        ],
    }
    return rows, audit


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signals-history", default="signals_history.json")
    parser.add_argument("--shadow-trades", default="shadow_trades.jsonl")
    parser.add_argument("--learning-events", default="shadow_learning_events.jsonl")
    parser.add_argument("--output", default="datasets/controlled_learning_dataset.jsonl")
    parser.add_argument("--audit", default="datasets/controlled_learning_dataset_audit.json")
    args = parser.parse_args()

    history = _read_json(args.signals_history, {})
    shadow = _read_jsonl(args.shadow_trades)
    events = _read_jsonl(args.learning_events)
    rows, audit = build_controlled_dataset(history, shadow, events)

    output = Path(args.output)
    audit_path = Path(args.audit)
    output.parent.mkdir(parents=True, exist_ok=True)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")
    print(json.dumps({"output": str(output), "audit": str(audit_path), **audit},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
