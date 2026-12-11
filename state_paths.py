"""Canonical filesystem paths for mutable runtime state and generated reports.

Legacy root-level files are moved lazily on first access. A collision is treated
as an error rather than silently overwriting either copy.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import warnings
from pathlib import Path, PurePosixPath


_MERGEABLE_JSON_OBJECTS = frozenset({
    "signals_history.json",
    "shadow_signals_history.json",
})
_MERGEABLE_AI_MEMORY_FILES = frozenset({"ai_memory.json"})
_MERGEABLE_TIMEFRAME_WEIGHTS = frozenset({
    "timeframe_weights.json",
    "shadow_timeframe_weights.json",
})
_MERGEABLE_LOG_MAINTENANCE = frozenset({"log_maintenance_state.json"})


def _safe_relative_name(name: str) -> Path:
    if not isinstance(name, str) or not name:
        raise ValueError("path name must be a non-empty relative path")
    pure = PurePosixPath(name)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ValueError("path must stay inside its managed directory")
    return Path(*pure.parts)


def _merge_jsonl_collision(legacy: Path, target: Path) -> None:
    """Merge two append-only JSONL copies, preserving unique records.

    Legacy records are kept first, followed by canonical records. Exact duplicate
    lines are retained only once, making retries idempotent if cleanup is
    interrupted after the canonical file has been replaced.
    """
    legacy_bytes = legacy.read_bytes()
    target_bytes = target.read_bytes()

    records = []
    seen = set()
    for raw_line in legacy_bytes.splitlines() + target_bytes.splitlines():
        line = raw_line.rstrip(b"\r")
        if not line or line in seen:
            continue
        seen.add(line)
        records.append(line)

    merged = b"".join(line + b"\n" for line in records)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(merged)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        temp_path = None
        legacy.unlink()
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _merge_json_object_collision(legacy: Path, target: Path) -> None:
    """Merge keyed primary/shadow signal histories without discarding conflicts."""
    with legacy.open(encoding="utf-8") as handle:
        legacy_data = json.load(handle)
    with target.open(encoding="utf-8") as handle:
        target_data = json.load(handle)

    if not isinstance(legacy_data, dict) or not isinstance(target_data, dict):
        raise ValueError("both JSON state files must contain objects")

    conflicts = [
        key for key in legacy_data.keys() & target_data.keys()
        if legacy_data[key] != target_data[key]
    ]
    if conflicts:
        preview = ", ".join(sorted(conflicts)[:5])
        raise ValueError(f"conflicting JSON object keys in {legacy.name}: {preview}")

    merged = dict(legacy_data)
    merged.update(target_data)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(merged, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        temp_path = None
        legacy.unlink()
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass



def _merge_ai_memory_collision(legacy: Path, target: Path) -> None:
    """Merge append-only AIMemory lessons, preserving order and unique entries."""
    with legacy.open(encoding="utf-8") as handle:
        legacy_data = json.load(handle)
    with target.open(encoding="utf-8") as handle:
        target_data = json.load(handle)

    if not isinstance(legacy_data, dict) or not isinstance(target_data, dict):
        raise ValueError("both AI memory files must contain objects")
    legacy_lessons = legacy_data.get("lessons")
    target_lessons = target_data.get("lessons")
    if not isinstance(legacy_lessons, list) or not isinstance(target_lessons, list):
        raise ValueError("AI memory lessons must be a list")
    if not all(isinstance(item, dict) for item in legacy_lessons + target_lessons):
        raise ValueError("AI memory lessons must contain objects")

    merged_lessons = []
    for lesson in legacy_lessons + target_lessons:
        if lesson not in merged_lessons:
            merged_lessons.append(lesson)
    merged = dict(legacy_data)
    merged.update(target_data)
    merged["lessons"] = merged_lessons

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(merged, handle, ensure_ascii=False, indent=2)
            handle.write(chr(10))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        temp_path = None
        legacy.unlink()
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _merge_timeframe_weights_collision(legacy: Path, target: Path) -> None:
    """Combine compatible learned timeframe models without double-counting shared IDs."""
    with legacy.open(encoding="utf-8") as handle:
        legacy_data = json.load(handle)
    with target.open(encoding="utf-8") as handle:
        target_data = json.load(handle)

    if not isinstance(legacy_data, dict) or not isinstance(target_data, dict):
        raise ValueError("timeframe weight state files must contain objects")
    # TimeframeWeights.load() intentionally resets any pre-v2 payload to
    # configured defaults. Cached snapshots can therefore contain the original
    # schema-less bootstrap files; normalize those exactly as the loader does
    # instead of aborting the whole agent startup.
    def is_current_schema(payload):
        return payload.get("schema_version") == 2

    legacy_version = legacy_data.get("schema_version")
    target_version = target_data.get("schema_version")
    if (
        legacy_version is not None and target_version is not None
        and legacy_version != target_version
    ):
        raise ValueError("incompatible timeframe weight schemas")
    for version in (legacy_version, target_version):
        if version is not None and version != 2:
            raise ValueError("unsupported timeframe weight schema")
    legacy_is_current = is_current_schema(legacy_data)
    target_is_current = is_current_schema(target_data)
    if legacy_is_current != target_is_current:
        legacy_data = legacy_data if legacy_is_current else {
            "schema_version": 2, "weights": {}, "update_counts": {},
            "processed_update_ids": [],
        }
        target_data = target_data if target_is_current else {
            "schema_version": 2, "weights": {}, "update_counts": {},
            "processed_update_ids": [],
        }
    elif not legacy_is_current:
        legacy_data = {
            "schema_version": 2, "weights": {}, "update_counts": {},
            "processed_update_ids": [],
        }
        target_data = {
            "schema_version": 2, "weights": {}, "update_counts": {},
            "processed_update_ids": [],
        }

    def validate_map(payload, key, value_type):
        value = payload.get(key)
        if not isinstance(value, dict):
            raise ValueError(f"timeframe weight {key} must be an object")
        for name, item in value.items():
            if (not isinstance(name, str) or not name
                    or not isinstance(item, value_type)
                    or isinstance(item, bool)):
                raise ValueError(f"invalid timeframe weight {key} entry")
            if key == "weights" and (not math.isfinite(item) or item < 0):
                raise ValueError("timeframe weights must be finite and non-negative")
            if key == "update_counts" and item < 0:
                raise ValueError("timeframe update counts must be non-negative")
        return value

    legacy_weights = validate_map(legacy_data, "weights", (int, float))
    target_weights = validate_map(target_data, "weights", (int, float))
    legacy_counts = validate_map(legacy_data, "update_counts", int)
    target_counts = validate_map(target_data, "update_counts", int)

    def processed_ids(payload):
        values = payload.get("processed_update_ids", [])
        if not isinstance(values, list) or not all(
            isinstance(value, str) for value in values
        ):
            raise ValueError("timeframe processed_update_ids must be a list of strings")
        return set(values)

    legacy_ids = processed_ids(legacy_data)
    target_ids = processed_ids(target_data)
    has_overlap = bool(legacy_ids & target_ids)
    merged_ids = sorted(legacy_ids | target_ids)[-5000:]

    merged_counts = {}
    for timeframe in legacy_counts.keys() | target_counts.keys():
        left = legacy_counts.get(timeframe, 0)
        right = target_counts.get(timeframe, 0)
        merged_counts[timeframe] = max(left, right) if has_overlap else left + right

    merged_weights = {}
    for timeframe in legacy_weights.keys() | target_weights.keys():
        left = legacy_weights.get(timeframe)
        right = target_weights.get(timeframe)
        if left is None:
            merged_weights[timeframe] = right
        elif right is None:
            merged_weights[timeframe] = left
        else:
            left_count = legacy_counts.get(timeframe, 0)
            right_count = target_counts.get(timeframe, 0)
            total_count = left_count + right_count
            if total_count:
                merged_weights[timeframe] = (
                    left * left_count + right * right_count
                ) / total_count
            else:
                merged_weights[timeframe] = (left + right) / 2

    if merged_weights:
        total_weight = sum(merged_weights.values())
        if not math.isfinite(total_weight) or total_weight <= 0:
            raise ValueError("merged timeframe weights must have a positive finite total")
        merged_weights = {
            timeframe: weight / total_weight
            for timeframe, weight in merged_weights.items()
        }

    merged = dict(legacy_data)
    merged.update(target_data)
    merged.update({
        "schema_version": legacy_data["schema_version"],
        "weights": merged_weights,
        "update_counts": merged_counts,
        "processed_update_ids": merged_ids,
    })

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent,
            prefix=f".{target.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(merged, handle, ensure_ascii=False, indent=2)
            handle.write(chr(10))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        temp_path = None
        legacy.unlink()
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass



def _merge_log_maintenance_collision(legacy: Path, target: Path) -> None:
    """Keep the latest completed daily-maintenance date from either snapshot."""
    with legacy.open(encoding="utf-8") as handle:
        legacy_data = json.load(handle)
    with target.open(encoding="utf-8") as handle:
        target_data = json.load(handle)
    if not isinstance(legacy_data, dict) or not isinstance(target_data, dict):
        raise ValueError("log maintenance state files must contain objects")
    dates = [
        payload.get("last_maintenance_date")
        for payload in (legacy_data, target_data)
        if payload.get("last_maintenance_date") is not None
    ]
    if any(
        not isinstance(value, str)
        or len(value) != 10
        or value[4] != "-"
        or value[7] != "-"
        for value in dates
    ):
        raise ValueError("invalid log maintenance date")
    if dates:
        from datetime import date
        for value in dates:
            date.fromisoformat(value)
        merged = {"last_maintenance_date": max(dates)}
    else:
        merged = {}
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent,
            prefix=f".{target.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(merged, handle, ensure_ascii=False, separators=(",", ":"))
            handle.write(chr(10))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
        temp_path = None
        legacy.unlink()
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _quarantine_legacy_collision(legacy: Path, target: Path, relative: Path) -> None:
    """Preserve unknown conflicting legacy bytes without blocking application startup."""
    payload = legacy.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    quarantine = target.parent / "_legacy_conflicts" / relative.parent / (
        f"{relative.name}.{digest}"
    )
    quarantine.parent.mkdir(parents=True, exist_ok=True)
    if quarantine.exists():
        if quarantine.read_bytes() != payload:
            raise FileExistsError(f"legacy state quarantine collision: {quarantine}")
        legacy.unlink()
        return
    os.replace(legacy, quarantine)
    warnings.warn(
        f"Conflicting legacy state preserved at {quarantine}; canonical state retained at {target}",
        RuntimeWarning,
        stacklevel=2,
    )


def _managed_path(name: str, *, root: Path | None, directory: str) -> Path:
    relative = _safe_relative_name(name)
    project_root = Path(root).resolve() if root is not None else Path(__file__).resolve().parent
    target_root = project_root / directory
    target = target_root / relative
    legacy = project_root / relative

    if legacy.exists() and target.exists():
        if (
            legacy.is_file() and target.is_file()
            and legacy.read_bytes() == target.read_bytes()
        ):
            # Exact byte identity is safe to collapse for any state format.
            legacy.unlink()
        elif relative.suffix.lower() == ".jsonl" and legacy.is_file() and target.is_file():
            _merge_jsonl_collision(legacy, target)
        elif (relative.as_posix() in _MERGEABLE_JSON_OBJECTS
              and legacy.is_file() and target.is_file()):
            _merge_json_object_collision(legacy, target)
        elif (relative.as_posix() in _MERGEABLE_AI_MEMORY_FILES
              and legacy.is_file() and target.is_file()):
            _merge_ai_memory_collision(legacy, target)
        elif (relative.as_posix() in _MERGEABLE_TIMEFRAME_WEIGHTS
              and legacy.is_file() and target.is_file()):
            _merge_timeframe_weights_collision(legacy, target)
        elif (relative.as_posix() in _MERGEABLE_LOG_MAINTENANCE
              and legacy.is_file() and target.is_file()):
            _merge_log_maintenance_collision(legacy, target)
        elif legacy.is_file() and target.is_file():
            _quarantine_legacy_collision(legacy, target, relative)
        else:
            raise FileExistsError(
                f"both legacy and canonical paths exist: {legacy} and {target}; "
                "directory collision requires explicit reconciliation"
            )
    if legacy.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(legacy, target)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
    return target


def state_path(name: str, *, root: Path | None = None) -> Path:
    """Return a path under state/, migrating a legacy root-level path safely."""
    return _managed_path(name, root=root, directory="state")


def report_path(name: str, *, root: Path | None = None) -> Path:
    """Return a path under reports/, migrating a legacy root-level report safely."""
    return _managed_path(name, root=root, directory="reports")
