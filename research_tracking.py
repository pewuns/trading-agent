"""Persist walk-forward attempts and immutable strategy versions per instrument."""
from __future__ import annotations

import hashlib
import math
import re
import subprocess
import uuid
from typing import Any

from experiment_log import ExperimentLog
from strategy_archive import StrategyArchive


def file_fingerprint(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return 'sha256:' + digest.hexdigest()


def current_source_revision() -> str:
    try:
        revision = subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], stderr=subprocess.DEVNULL, text=True,
        ).strip()
        dirty = subprocess.call(
            ['git', 'diff', '--quiet', '--ignore-submodules', '--'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) != 0
        return revision + ('-dirty' if dirty else '')
    except (OSError, subprocess.CalledProcessError):
        return 'unknown'


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError(f'unsupported research metadata type: {type(value).__name__}')


def _strategy_version(strategy_id: str) -> str:
    match = re.search(r'_v(\d+)$', strategy_id)
    if not match:
        raise ValueError(f'{strategy_id} must have an explicit _vN strategy version suffix')
    return f'{match.group(1)}.0.0'


def record_walk_forward_research(instrument: str, strategies: list[Any], result: dict,
                                 dataset_fingerprint: str, source_revision: str, *,
                                 experiment_root='research_experiments',
                                 archive_root='strategy_archive', run_id: str | None = None) -> dict:
    """Record aggregate and per-fold attempts; never accepts sealed holdout results."""
    if not dataset_fingerprint or not dataset_fingerprint.startswith('sha256:'):
        raise ValueError('dataset_fingerprint must be a SHA-256 fingerprint')
    if not source_revision:
        raise ValueError('source_revision is required')
    if result.get('instrument') != instrument:
        raise ValueError('result instrument does not match research instrument')
    folds = result.get('candidate_report', result).get('folds')
    summaries = result.get('candidate_report', result).get('summary')
    if not isinstance(folds, list) or not isinstance(summaries, dict):
        raise ValueError('result must contain candidate folds and summaries')
    run_id = run_id or str(uuid.uuid4())
    log = ExperimentLog(experiment_root)
    archive = StrategyArchive(archive_root)
    archived, trials = [], 0

    for strategy in strategies:
        if isinstance(strategy, dict):
            strategy_id = strategy['strategy_id']
            parameters = _json_safe(strategy.get('parameters', {}))
        else:
            strategy_id = strategy.strategy_id
            parameters = _json_safe({key: value for key, value in vars(strategy).items() if key != 'strategy_id'})
        version = _strategy_version(strategy_id)
        aggregate_id = f'{run_id}:{strategy_id}:aggregate'
        aggregate = _json_safe(summaries[strategy_id])
        log.record_trial({
            'experiment_id': aggregate_id, 'instrument': instrument,
            'strategy_id': strategy_id, 'strategy_version': version,
            'trial_type': 'walk_forward_strategy_aggregate', 'status': 'completed',
            'dataset_fingerprint': dataset_fingerprint, 'data_split': 'walk_forward',
            'parameters': parameters, 'metrics': aggregate,
            'source_revision': source_revision, 'run_id': run_id,
        })
        archive_record = archive.archive_version(
            instrument=instrument, strategy_id=strategy_id, version=version,
            parameters=parameters, source_experiment_id=aggregate_id,
            source_revision=source_revision,
        )
        archived.append(archive_record)

        for fold in folds:
            fold_metrics = _json_safe(fold['strategies'][strategy_id])
            log.record_trial({
                'experiment_id': f'{run_id}:{strategy_id}:fold:{fold["fold"]}',
                'instrument': instrument, 'strategy_id': strategy_id,
                'strategy_version': version, 'trial_type': 'walk_forward_fold',
                'status': 'completed', 'dataset_fingerprint': dataset_fingerprint,
                'data_split': 'walk_forward', 'parameters': parameters,
                'metrics': fold_metrics, 'fold': fold['fold'],
                'test_window': _json_safe(fold.get('test', {})),
                'source_revision': source_revision, 'run_id': run_id,
            })
            trials += 1
    return {'run_id': run_id, 'instrument': instrument,
            'strategies_archived': len(archived), 'fold_trials_recorded': trials,
            'experiment_log': str(log.path_for(instrument)),
            'strategy_archive': str(archive.path_for(instrument))}
