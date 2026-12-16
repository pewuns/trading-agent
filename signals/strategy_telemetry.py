"""Versioned, append-only strategy evaluation telemetry and deterministic replay."""

from __future__ import annotations

import hashlib
import json
import math
import os
import uuid
from dataclasses import fields, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Mapping

from strategies.interface import MarketSnapshot, StrategyContext

SCHEMA_VERSION = 1


def json_safe(value: Any):
    """Convert supported runtime values to strict, deterministic JSON values."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return json_safe(value.value)
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value):
        return {
            item.name: json_safe(getattr(value, item.name))
            for item in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [json_safe(item) for item in sorted(value, key=repr)]
    if hasattr(value, "tolist"):
        return json_safe(value.tolist())
    if hasattr(value, "item"):
        return json_safe(value.item())
    raise TypeError(f"unsupported telemetry value: {type(value).__name__}")


def build_strategy_evaluation_event(
    *,
    snapshot: MarketSnapshot,
    context: StrategyContext,
    evaluation,
    strategy_number: int,
    strategy_id: str,
    data_source: str | None = None,
    spread_source: str | None = None,
    spread_value: float | None = None,
    costs_verified: bool = False,
    source_revision: str | None = None,
    recorded_at: datetime | None = None,
) -> dict[str, Any]:
    """Capture all point-in-time inputs and outputs required to replay V1."""
    score_result = evaluation.diagnostics.get("score_result", {})
    model_prediction = score_result.get("feature_weights_prediction")
    snapshot_context = {
        key: value for key, value in snapshot.context.items()
        if key != "feature_weights"
    }
    snapshot_context["feature_weights_prediction"] = model_prediction
    snapshot_payload = {
        "instrument": snapshot.instrument,
        "timestamp": snapshot.timestamp,
        "timeframe": snapshot.timeframe,
        "price": snapshot.price,
        "indicators": snapshot.indicators,
        "features": snapshot.features,
        "context": snapshot_context,
    }
    context_payload = {
        "parameters": context.parameters,
        "account_equity": context.account_equity,
        "risk_fraction": context.risk_fraction,
    }
    safe_snapshot = json_safe(snapshot_payload)
    safe_context = json_safe(context_payload)
    config_payload = {
        "strategy_id": strategy_id,
        "strategy_number": strategy_number,
        "strategy_context": safe_context,
    }
    config_hash = hashlib.sha256(
        json.dumps(config_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    required_context = {
        "combined", "regime", "divergences", "news_analysis",
        "macro_analysis", "chart_ai_analysis", "features",
        "support_resistance_direction", "entry_opens", "entry_closes",
    }
    recorded_source_revision = source_revision or os.environ.get("GITHUB_SHA")
    exact_inputs = (
        recorded_source_revision is not None
        and data_source is not None
        and strategy_id == "current_mtf_v1"
        and required_context.issubset(snapshot_context)
        and not (score_result.get("model_used") and model_prediction is None)
    )
    now = recorded_at or datetime.now(timezone.utc)
    event = {
        "schema_version": SCHEMA_VERSION,
        "event_type": "strategy_evaluation",
        "event_id": uuid.uuid4().hex,
        "recorded_at": now,
        "decision_at": snapshot.timestamp,
        "instrument": snapshot.instrument,
        "strategy": {
            "number": strategy_number,
            "id": strategy_id,
            "source_revision": recorded_source_revision,
            "config_hash": config_hash,
        },
        "data_lineage": {
            "data_source": data_source,
            "spread_source": spread_source,
            "spread_value": spread_value,
            "costs_verified": bool(costs_verified),
        },
        "replay_fidelity": "exact_live_v1" if exact_inputs else "incomplete_or_proxy",
        "snapshot": safe_snapshot,
        "strategy_context": safe_context,
        "evaluation": {
            "signal": json_safe(evaluation.signal),
            "diagnostics": json_safe(evaluation.diagnostics),
            "rejection_stage": evaluation.rejection_stage,
            "rejection_reason": evaluation.rejection_reason,
        },
    }
    return json_safe(event)


def append_strategy_event(file_path: str, event: Mapping[str, Any], logger) -> bool:
    """Append one schema-validated JSON event and fsync it to the JSONL ledger."""
    try:
        if event.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("unsupported strategy telemetry schema version")
        record = json.dumps(
            json_safe(event), ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
        directory = os.path.dirname(os.path.abspath(file_path))
        os.makedirs(directory, exist_ok=True)
        with open(file_path, "a", encoding="utf-8") as handle:
            handle.write(record + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return True
    except Exception as exc:
        logger.error(f"Nie udało się zapisać telemetry strategii {file_path}: {exc}")
        return False



def build_position_bar_event(
    *, signal, bar, bar_close_time, bracket_result, strategy_decision,
    bars_held, mae_percent, mfe_percent,
):
    """Capture one completed-bar decision without claiming a broker fill."""
    return json_safe({
        "schema_version": SCHEMA_VERSION,
        "event_type": "position_bar",
        "event_id": uuid.uuid4().hex,
        "recorded_at": datetime.now(timezone.utc),
        "signal_id": signal.get("signal_id"),
        "instrument": signal.get("name"),
        "strategy": {
            "number": signal.get("strategy_number"),
            "id": signal.get("strategy_id"),
        },
        "bar_timestamp": bar.get("timestamp"),
        "bar_close_timestamp": bar_close_time,
        "timeframe": signal.get("timeframe", "15m"),
        "bar": {
            "open": bar.get("open"), "high": bar.get("high"),
            "low": bar.get("low"), "close": bar.get("close"),
        },
        "bracket_evaluation": bracket_result,
        "strategy_decision": strategy_decision,
        "bars_held": bars_held,
        "excursions": {"mae_percent": mae_percent, "mfe_percent": mfe_percent},
        "execution_mode": "signal_lifecycle_simulation",
        "actual_broker_fill": False,
    })


def build_position_closed_event(
    *, signal, outcome, exit_price, exit_at, trade_result, close_source,
):
    """Capture the final lifecycle result and explicit execution limitations."""
    return json_safe({
        "schema_version": SCHEMA_VERSION,
        "event_type": "position_closed",
        "event_id": uuid.uuid4().hex,
        "recorded_at": datetime.now(timezone.utc),
        "signal_id": signal.get("signal_id"),
        "instrument": signal.get("name"),
        "strategy": {
            "number": signal.get("strategy_number"),
            "id": signal.get("strategy_id"),
        },
        "outcome": outcome,
        "exit_reason": signal.get("exit_reason"),
        "exit_price": exit_price,
        "exit_at": exit_at,
        "close_source": close_source,
        "trade_result": trade_result,
        "mae_percent": signal.get("mae_percent"),
        "mfe_percent": signal.get("mfe_percent"),
        "costs_verified": bool(signal.get("costs_verified", False)),
        "execution_mode": "signal_lifecycle_simulation",
        "actual_broker_fill": False,
    })

def replay_current_strategy_event(
    event: Mapping[str, Any], *, strategy, expected_source_revision: str | None = None,
):
    """Rebuild the V1 snapshot/context and replay using the recorded model prediction."""
    if event.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported strategy telemetry schema version")
    strategy_meta = event.get("strategy") or {}
    if strategy_meta.get("id") != "current_mtf_v1":
        raise ValueError("exact replay currently supports strategy 1 only")
    if getattr(strategy, "strategy_id", None) != strategy_meta.get("id"):
        raise ValueError("replay strategy_id does not match the recorded event")
    if getattr(strategy, "strategy_number", None) != strategy_meta.get("number"):
        raise ValueError("replay strategy_number does not match the recorded event")
    recorded_revision = strategy_meta.get("source_revision")
    if recorded_revision is not None and expected_source_revision != recorded_revision:
        raise ValueError("replay source revision does not match the recorded event")
    if event.get("replay_fidelity") != "exact_live_v1":
        raise ValueError("event is incomplete or proxy data; exact replay is not permitted")
    context_payload = event["strategy_context"]
    config_payload = {
        "strategy_id": strategy_meta["id"],
        "strategy_number": strategy_meta["number"],
        "strategy_context": context_payload,
    }
    config_hash = hashlib.sha256(
        json.dumps(config_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if config_hash != strategy_meta.get("config_hash"):
        raise ValueError("recorded strategy configuration fingerprint is invalid")
    snapshot_data = event["snapshot"]
    snapshot = MarketSnapshot(
        instrument=snapshot_data["instrument"],
        timestamp=datetime.fromisoformat(snapshot_data["timestamp"]),
        timeframe=snapshot_data["timeframe"],
        price=snapshot_data["price"],
        indicators=snapshot_data["indicators"],
        features=snapshot_data["features"],
        context=snapshot_data["context"],
    )
    context_data = context_payload
    context = StrategyContext(
        parameters=context_data["parameters"],
        account_equity=context_data.get("account_equity"),
        risk_fraction=context_data["risk_fraction"],
    )
    return strategy.evaluate(snapshot, context)
