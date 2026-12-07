"""Shared path and JSON helpers for the append-only research registry."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def instrument_slug(instrument: str) -> str:
    if not isinstance(instrument, str) or not instrument.strip():
        raise ValueError('instrument is required')
    value = (instrument.strip().upper().replace('/', '_')
             .replace('&', '_AND_').replace(' ', '_'))
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9_.-]{0,63}', value):
        raise ValueError('instrument contains unsupported path characters')
    return value


def canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError('registry values must be finite JSON data') from exc


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_aware_timestamp(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError('created_at must be a timezone-aware ISO-8601 timestamp')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError('created_at must be a timezone-aware ISO-8601 timestamp') from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError('created_at must be a timezone-aware ISO-8601 timestamp')
    return parsed.astimezone(timezone.utc).isoformat()
