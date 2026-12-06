"""Immutable, per-instrument archive of versioned strategy configurations."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None

from research_registry_utils import instrument_slug, utc_now, validate_aware_timestamp, canonical_json, sha256_json


class StrategyArchive:
    STATES = {'candidate', 'validated', 'rejected', 'retired'}

    def __init__(self, root: str | Path = 'strategy_archive'):
        self.root = Path(root)

    def path_for(self, instrument: str) -> Path:
        return self.root / instrument_slug(instrument) / 'versions.jsonl'

    def archive_version(self, *, instrument: str, strategy_id: str, version: str,
                        parameters: Mapping[str, Any], source_experiment_id: str,
                        source_revision: str, state: str = 'candidate',
                        created_at: str | None = None) -> dict[str, Any]:
        if not isinstance(strategy_id, str) or not strategy_id.strip():
            raise ValueError('strategy_id is required')
        if not isinstance(version, str) or not version.strip():
            raise ValueError('version is required')
        if not isinstance(parameters, Mapping):
            raise ValueError('parameters must be a JSON object')
        if not source_experiment_id or not source_revision:
            raise ValueError('source_experiment_id and source_revision are required')
        if state not in self.STATES:
            raise ValueError(f'state must be one of {sorted(self.STATES)}')
        params = dict(parameters)
        record = {
            'schema_version': 1,
            'instrument': instrument.strip(),
            'instrument_key': instrument_slug(instrument),
            'strategy_id': strategy_id.strip(),
            'version': version.strip(),
            'parameters': params,
            'config_hash': sha256_json(params),
            'source_experiment_id': source_experiment_id,
            'source_revision': source_revision,
            'state': state,
            'created_at': validate_aware_timestamp(created_at or utc_now()),
        }
        encoded = canonical_json(record)
        path = self.path_for(instrument)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a+', encoding='utf-8') as handle:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.seek(0)
                for line in handle:
                    existing = json.loads(line)
                    key = (existing.get('strategy_id'), existing.get('version'))
                    if key == (record['strategy_id'], record['version']):
                        if existing.get('config_hash') == record['config_hash'] and existing.get('source_experiment_id') == source_experiment_id and existing.get('source_revision') == source_revision:
                            return existing
                        raise ValueError('strategy version is immutable; create a new version instead')
                handle.seek(0, os.SEEK_END)
                handle.write(encoded + '\n')
                handle.flush()
                os.fsync(handle.fileno())
                return record
            finally:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def list_versions(self, instrument: str, strategy_id: str | None = None) -> list[dict[str, Any]]:
        path = self.path_for(instrument)
        if not path.exists():
            return []
        with path.open('r', encoding='utf-8') as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
        if strategy_id is not None:
            rows = [row for row in rows if row['strategy_id'] == strategy_id]
        return rows

    def get_version(self, instrument: str, strategy_id: str, version: str) -> dict[str, Any] | None:
        return next((row for row in self.list_versions(instrument, strategy_id)
                     if row['version'] == version), None)
