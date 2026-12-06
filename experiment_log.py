"""Append-only, per-instrument log of every strategy research attempt.

This ledger is agent-visible research metadata. Sealed hold-out outcomes must
never be written here; they belong in a separate access-controlled evaluator.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None

from research_registry_utils import instrument_slug, utc_now, validate_aware_timestamp, canonical_json


class ExperimentLog:
    STATUSES = {'created', 'running', 'completed', 'rejected', 'failed', 'cancelled'}
    SPLITS = {'research', 'validation', 'walk_forward', 'paper'}
    REQUIRED = ('experiment_id', 'instrument', 'strategy_id', 'strategy_version',
                'trial_type', 'status', 'dataset_fingerprint', 'data_split')

    def __init__(self, root: str | Path = 'research_experiments'):
        self.root = Path(root)

    def path_for(self, instrument: str) -> Path:
        return self.root / instrument_slug(instrument) / 'experiment_log.jsonl'

    def record_trial(self, trial: Mapping[str, Any]) -> bool:
        if not isinstance(trial, Mapping):
            raise TypeError('trial must be a mapping')
        missing = [key for key in self.REQUIRED if trial.get(key) in (None, '')]
        if missing:
            raise ValueError(f'missing required trial fields: {", ".join(missing)}')
        if trial['status'] not in self.STATUSES:
            raise ValueError(f"status must be one of {sorted(self.STATUSES)}")
        if trial['data_split'] not in self.SPLITS:
            raise ValueError('sealed_holdout is intentionally not accepted by the agent-visible Experiment Log')
        if not isinstance(trial['parameters'] if 'parameters' in trial else {}, Mapping):
            raise ValueError('parameters must be a JSON object')
        record = dict(trial)
        record['instrument'] = str(trial['instrument']).strip()
        record['instrument_key'] = instrument_slug(record['instrument'])
        record['created_at'] = validate_aware_timestamp(record.get('created_at', utc_now()))
        record.setdefault('parameters', {})
        record.setdefault('metrics', {})
        record.setdefault('rejection_reason', None)
        record['schema_version'] = 1
        encoded = canonical_json(record)
        path = self.path_for(record['instrument'])
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a+', encoding='utf-8') as handle:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.seek(0)
                for line in handle:
                    existing = json.loads(line)
                    if existing.get('experiment_id') == record['experiment_id']:
                        existing_for_compare = {key: value for key, value in existing.items() if key != 'created_at'}
                        record_for_compare = {key: value for key, value in record.items() if key != 'created_at'}
                        if canonical_json(existing_for_compare) == canonical_json(record_for_compare):
                            return False
                        raise ValueError('experiment_id already exists with different content')
                handle.seek(0, os.SEEK_END)
                handle.write(encoded + '\n')
                handle.flush()
                os.fsync(handle.fileno())
                return True
            finally:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def list_trials(self, instrument: str) -> list[dict[str, Any]]:
        path = self.path_for(instrument)
        if not path.exists():
            return []
        with path.open('r', encoding='utf-8') as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def summary(self, instrument: str) -> dict[str, Any]:
        rows = self.list_trials(instrument)
        return {
            'instrument': instrument,
            'total_trials': len(rows),
            'by_status': {status: sum(row['status'] == status for row in rows)
                          for status in sorted(self.STATUSES)},
            'by_data_split': {split: sum(row['data_split'] == split for row in rows)
                              for split in sorted(self.SPLITS)},
            'unique_strategies': sorted({row['strategy_id'] for row in rows}),
        }
