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
            "volume": bar.get("volume"),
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


def replay_position_lifecycle(
    signal: Mapping[str, Any],
    bars,
    *,
    strategy=None,
    strategy_context: StrategyContext | None = None,
    forced_exit: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Replay a position over completed OHLCV bars in strict chronological order.

    This is a deterministic signal-lifecycle simulation, not a broker execution
    reconstruction. Each bar is evaluated independently in sequence: bracket
    rules first (SL wins ties and gap fills preserve the live lifecycle rules),
    then the opening strategy's exit policy, then an explicitly supplied
    forced exit. No future bar is exposed to a strategy decision.
    """
    from datetime import timedelta
    from math import isfinite
    from signals.lifecycle import evaluate_bar
    from signals.outcomes import calculate_trade_result
    from strategies.interface import (
        Direction, ExitAction, MarketSnapshot, PositionState, StrategyContext,
    )

    if not isinstance(signal, Mapping):
        raise TypeError("signal must be a mapping")
    replay_signal = dict(signal)
    direction = str(replay_signal.get("direction", "")).upper()
    if direction not in ("LONG", "SHORT"):
        raise ValueError("signal direction must be LONG or SHORT")
    try:
        entry = float(replay_signal["entry"])
        stop_loss = float(replay_signal["stop_loss"])
        take_profit = float(replay_signal["take_profit"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("signal entry, stop_loss and take_profit are required numbers") from error
    if not all(isfinite(value) and value > 0 for value in (entry, stop_loss, take_profit)):
        raise ValueError("signal prices must be finite and positive")
    if direction == "LONG" and not stop_loss < entry < take_profit:
        raise ValueError("invalid LONG bracket")
    if direction == "SHORT" and not take_profit < entry < stop_loss:
        raise ValueError("invalid SHORT bracket")

    def parse_timestamp(value):
        if isinstance(value, datetime):
            parsed = value
        else:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("bar timestamps must be timezone-aware")
        return parsed

    normalized_bars = []
    missing_fields = set()
    previous_timestamp = None
    for index, raw_bar in enumerate(bars):
        if not isinstance(raw_bar, Mapping):
            raise ValueError(f"bar {index} must be a mapping")
        # Accept both raw OHLCV rows and the persisted position_bar event
        # envelope emitted by build_position_bar_event.
        if isinstance(raw_bar.get("bar"), Mapping):
            telemetry_event = raw_bar
            raw_bar = dict(telemetry_event["bar"])
            raw_bar["timestamp"] = telemetry_event.get("bar_timestamp")
        if "timestamp" not in raw_bar or raw_bar["timestamp"] is None:
            raise ValueError(f"bar {index} is missing timestamp")
        timestamp = parse_timestamp(raw_bar["timestamp"])
        if previous_timestamp is not None and timestamp <= previous_timestamp:
            raise ValueError("bars must have strictly increasing, unique timestamps")
        previous_timestamp = timestamp
        normalized = {"timestamp": timestamp}
        for field in ("open", "high", "low", "close", "volume"):
            raw_value = raw_bar.get(field)
            if raw_value is None:
                missing_fields.add(field)
                normalized[field] = None
                continue
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                missing_fields.add(field)
                normalized[field] = None
                continue
            if not isfinite(value) or (field != "volume" and value <= 0) or (field == "volume" and value < 0):
                raise ValueError(f"bar {index} has invalid {field}")
            normalized[field] = value
        if any(normalized[field] is None for field in ("open", "high", "low", "close")):
            raise ValueError(f"bar {index} lacks valid OHLC prices")
        if (normalized["high"] < max(normalized["open"], normalized["close"], normalized["low"])
                or normalized["low"] > min(normalized["open"], normalized["close"], normalized["high"])):
            raise ValueError(f"bar {index} has inconsistent OHLC values")
        normalized_bars.append(normalized)

    fingerprint_payload = [
        {
            "timestamp": item["timestamp"].isoformat(),
            "open": item["open"], "high": item["high"], "low": item["low"],
            "close": item["close"], "volume": item["volume"],
        }
        for item in normalized_bars
    ]
    fingerprint = hashlib.sha256(json.dumps(
        fingerprint_payload, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()

    timeframe = str(replay_signal.get("timeframe") or "15m").lower()
    timeframe_seconds = 900
    try:
        import re
        match = re.fullmatch(r"(\d+)(m|h|d)", timeframe)
        if match:
            timeframe_seconds = int(match.group(1)) * {"m": 60, "h": 3600, "d": 86400}[match.group(2)]
            if timeframe_seconds <= 0:
                raise ValueError
    except (TypeError, ValueError):
        raise ValueError("invalid signal timeframe")

    if strategy_context is None:
        strategy_context = StrategyContext(
            parameters=replay_signal.get("strategy_parameters") or {},
            risk_fraction=float(replay_signal.get("risk_fraction") or 0.01),
        )
    bars_held = int(replay_signal.get("bars_held") or 0)
    mae_percent = float(replay_signal.get("mae_percent") or 0.0)
    mfe_percent = float(replay_signal.get("mfe_percent") or 0.0)
    risk_distance = float(replay_signal.get("risk_distance") or abs(entry - stop_loss))
    events = []
    close = None

    for bar in normalized_bars:
        bar_close_at = bar["timestamp"] + timedelta(seconds=timeframe_seconds)
        bracket = evaluate_bar(replay_signal, bar)
        mae_percent = min(mae_percent, bracket["adverse_move"])
        mfe_percent = max(mfe_percent, bracket["favorable_move"])
        strategy_event = None
        if bracket["outcome"] is not None:
            close = {
                "outcome": bracket["outcome"], "exit_reason": bracket["exit_reason"],
                "exit_price": bracket["exit_price"], "exit_at": bar_close_at,
                "bar_timestamp": bar["timestamp"], "close_source": "bracket",
            }
        elif strategy is not None:
            position = PositionState(
                instrument=str(replay_signal.get("name") or replay_signal.get("instrument") or "UNKNOWN"),
                strategy_id=str(replay_signal.get("strategy_id") or getattr(strategy, "strategy_id", "unknown")),
                direction=Direction(direction), entry=entry, stop_loss=stop_loss,
                take_profit=take_profit,
                opened_at=parse_timestamp(replay_signal.get("timestamp") or bar["timestamp"]),
                bars_held=bars_held, metadata=replay_signal.get("strategy_metadata") or {},
            )
            snapshot = MarketSnapshot(
                instrument=position.instrument, timestamp=bar_close_at,
                timeframe=timeframe, price=bar["close"],
                indicators={key: bar[key] for key in ("open", "high", "low", "close", "volume")},
                context={"signal_metadata": replay_signal.get("strategy_metadata") or {}},
            )
            decision = strategy.manage_position(position, snapshot, strategy_context)
            strategy_event = {
                "action": decision.action, "reason": decision.reason,
                "reference_price": decision.reference_price, "metadata": decision.metadata,
            }
            if decision.action == ExitAction.CLOSE:
                exit_price = decision.reference_price if decision.reference_price is not None else bar["close"]
                directional_move = exit_price - entry if direction == "LONG" else entry - exit_price
                close = {
                    "outcome": "win" if directional_move > 0 else "loss",
                    "exit_reason": decision.reason, "exit_price": exit_price,
                    "exit_at": bar_close_at, "bar_timestamp": bar["timestamp"],
                    "close_source": "strategy",
                }

        bars_held += 1
        events.append({
            "event_type": "position_bar", "bar_timestamp": bar["timestamp"],
            "bar_close_timestamp": bar_close_at, "bar": dict(bar),
            "bracket_evaluation": bracket, "strategy_decision": strategy_event,
            "bars_held": bars_held,
            "excursions": {"mae_percent": mae_percent, "mfe_percent": mfe_percent},
            "execution_mode": "signal_lifecycle_simulation", "actual_broker_fill": False,
        })
        if close is not None:
            break

    if close is None and forced_exit is not None:
        try:
            forced_price = float(forced_exit["price"])
            forced_at = parse_timestamp(forced_exit["timestamp"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("forced_exit requires a valid price and timezone-aware timestamp") from error
        if not isfinite(forced_price) or forced_price <= 0:
            raise ValueError("forced exit price must be finite and positive")
        directional_move = forced_price - entry if direction == "LONG" else entry - forced_price
        move_percent = directional_move / entry * 100.0
        mae_percent = min(mae_percent, move_percent)
        mfe_percent = max(mfe_percent, move_percent)
        close = {
            "outcome": "timeout", "exit_reason": str(forced_exit.get("reason") or "forced_exit"),
            "exit_price": forced_price, "exit_at": forced_at,
            "bar_timestamp": None, "close_source": "forced",
        }

    trade_result = None
    if close is not None:
        trade_result = calculate_trade_result(
            direction, entry, close["exit_price"], risk_distance,
            replay_signal.get("spread_abs_estimate", 0.0),
            replay_signal.get("costs_verified", False),
        )
        close["trade_result"] = trade_result

    result = {
        "signal_id": replay_signal.get("signal_id"),
        "strategy": {
            "number": replay_signal.get("strategy_number"),
            "id": replay_signal.get("strategy_id"),
        },
        "events": events,
        "closed": close is not None,
        "close": close,
        "metrics": {
            "bars_held": bars_held, "mae_percent": mae_percent,
            "mfe_percent": mfe_percent,
            "gross_r_multiple": trade_result["gross_r_multiple"] if trade_result else None,
            "net_r_multiple": trade_result["net_r_multiple"] if trade_result else None,
        },
        "data_quality": {
            "bar_count": len(normalized_bars),
            "complete": bool(normalized_bars) and not missing_fields,
            "missing_fields": sorted(missing_fields),
            "ohlcv_fingerprint": fingerprint,
        },
        "execution_mode": "signal_lifecycle_simulation",
        "actual_broker_fill": False,
    }
    result["deterministic_hash"] = hashlib.sha256(json.dumps(
        json_safe(result), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()
    result["replay_fidelity"] = (
        "complete_ohlcv_simulation" if result["data_quality"]["complete"]
        else "incomplete_ohlcv_simulation"
    )
    return json_safe(result)
