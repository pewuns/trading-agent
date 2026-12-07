"""Pluggable, bounded research loop: Builder -> Backtest -> blind Critic.

This orchestrator is research-only. It deliberately accepts development/research
splits only; sealed holdout evaluation is a separate, one-shot process.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol

from post_backtest_critic import RejectReviseController
from research_registry_utils import sha256_json
from strategy_archive import StrategyArchive


@dataclass(frozen=True)
class ResearchCandidate:
    strategy_id: str
    version: str
    parameters: Mapping[str, Any]
    rationale: str = field(default='', repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.strategy_id or not self.version:
            raise ValueError('candidate strategy_id and version are required')
        if not isinstance(self.parameters, Mapping):
            raise ValueError('candidate parameters must be a mapping')
        # Fail early if the config cannot be archived as canonical JSON.
        sha256_json(dict(self.parameters))


class CandidateBuilder(Protocol):
    def build_initial(self, *, instrument: str, hypothesis_id: str,
                      context: Mapping[str, Any]) -> ResearchCandidate: ...

    def revise(self, *, previous_candidate: ResearchCandidate,
               feedback: Mapping[str, Any], attempt_number: int) -> ResearchCandidate: ...


class BacktestEvaluator(Protocol):
    def __call__(self, candidate: ResearchCandidate) -> Mapping[str, Any]: ...


class ResearchOrchestrator:
    """Run at most three immutable candidate versions for one hypothesis.

    Builder feedback contains only critic reason codes, thresholds and numeric
    aggregate metrics. Per-trade rows, raw OOS data and builder rationale are
    never sent to the critic or back to the builder.
    """

    ALLOWED_SPLITS = {'research', 'validation'}

    def __init__(self, *, builder: CandidateBuilder, evaluator: BacktestEvaluator,
                 controller: RejectReviseController | None = None,
                 archive: StrategyArchive | None = None, max_attempts: int = 3):
        if not isinstance(max_attempts, int) or max_attempts < 1:
            raise ValueError('max_attempts must be a positive integer')
        if controller is not None and max_attempts != controller.max_iterations:
            raise ValueError('max_attempts must match controller.max_iterations')
        self.builder = builder
        self.evaluator = evaluator
        self.controller = controller or RejectReviseController(max_iterations=max_attempts)
        self.archive = archive or StrategyArchive()
        self.max_attempts = max_attempts

    @staticmethod
    def _feedback(outcome: Mapping[str, Any]) -> dict[str, Any]:
        critique = outcome['critique']
        return {
            'verdict': critique['verdict'],
            'reasons': list(critique['reasons']),
            'observed_metrics': dict(critique['observed_metrics']),
            'missing_metrics': list(critique['missing_metrics']),
            'thresholds': dict(critique['thresholds']),
            'costs_complete': critique.get('costs_complete'),
        }

    def _record_evaluation_failure(self, *, instrument: str, hypothesis_id: str,
                                   candidate: ResearchCandidate, dataset_fingerprint: str,
                                   source_revision: str, iteration: int, data_split: str,
                                   error: Exception) -> None:
        self.controller.experiment_log.record_trial({
            'experiment_id': f'{hypothesis_id}:attempt:{iteration}',
            'instrument': instrument, 'strategy_id': candidate.strategy_id,
            'strategy_version': candidate.version,
            'trial_type': 'post_backtest_critic_attempt', 'status': 'failed',
            'dataset_fingerprint': dataset_fingerprint, 'data_split': data_split,
            'parameters': dict(candidate.parameters), 'metrics': {},
            'hypothesis_id': hypothesis_id, 'iteration': iteration,
            'action': 'ERROR',
            'rejection_reason': f'backtest_evaluator_error:{type(error).__name__}',
            'source_revision': source_revision,
        })

    def run_hypothesis(self, *, instrument: str, hypothesis_id: str,
                       dataset_fingerprint: str, source_revision: str,
                       context: Mapping[str, Any], data_split: str = 'validation') -> dict[str, Any]:
        if not instrument or not hypothesis_id or not source_revision:
            raise ValueError('instrument, hypothesis_id and source_revision are required')
        if not dataset_fingerprint.startswith('sha256:'):
            raise ValueError('dataset_fingerprint must be a SHA-256 fingerprint')
        if data_split not in self.ALLOWED_SPLITS:
            raise ValueError('Reject/Revise may use research or validation data only; sealed holdout, walk-forward OOS and paper are excluded')
        if not isinstance(context, Mapping):
            raise ValueError('context must be a mapping')

        candidate = self.builder.build_initial(
            instrument=instrument, hypothesis_id=hypothesis_id, context=dict(context))
        if not isinstance(candidate, ResearchCandidate):
            raise TypeError('builder must return ResearchCandidate')

        seen_versions: set[tuple[str, str]] = set()
        seen_configs: set[str] = set()
        outcomes = []
        for iteration in range(1, self.max_attempts + 1):
            version_key = (candidate.strategy_id, candidate.version)
            config_hash = sha256_json(dict(candidate.parameters))
            if version_key in seen_versions:
                raise ValueError('each revision must use a new immutable strategy version')
            if config_hash in seen_configs:
                raise ValueError('each revision must change strategy configuration')
            seen_versions.add(version_key)
            seen_configs.add(config_hash)

            experiment_id = f'{hypothesis_id}:attempt:{iteration}'
            self.archive.archive_version(
                instrument=instrument, strategy_id=candidate.strategy_id,
                version=candidate.version, parameters=dict(candidate.parameters),
                source_experiment_id=experiment_id, source_revision=source_revision,
                state='candidate')

            try:
                results = self.evaluator(candidate)
                if not isinstance(results, Mapping):
                    raise TypeError('backtest evaluator must return a metrics mapping')
            except Exception as exc:
                self._record_evaluation_failure(
                    instrument=instrument, hypothesis_id=hypothesis_id,
                    candidate=candidate, dataset_fingerprint=dataset_fingerprint,
                    source_revision=source_revision, iteration=iteration,
                    data_split=data_split, error=exc)
                raise
            # Copy the result envelope and strip everything except explicitly
            # supported metrics plus the independent execution-cost gate.
            metrics = {key: results[key] for key in (
                'expectancy_r', 'profit_factor', 'max_drawdown_r', 'wfe',
                'wfe_pass_ratio', 'positive_fold_ratio', 'costs_complete')
                if key in results}
            if metrics.get('costs_complete') is not True:
                metrics['costs_complete'] = False

            outcome = self.controller.record_attempt(
                instrument=instrument, hypothesis_id=hypothesis_id,
                strategy_id=candidate.strategy_id, strategy_version=candidate.version,
                dataset_fingerprint=dataset_fingerprint, source_revision=source_revision,
                iteration=iteration, metrics=metrics,
                parameters=dict(candidate.parameters), data_split=data_split)
            outcomes.append(outcome)
            if outcome['action'] != 'REVISE':
                return {
                    'hypothesis_id': hypothesis_id, 'instrument': instrument,
                    'action': outcome['action'], 'attempts': iteration,
                    'attempt_results': outcomes,
                    'final_strategy_id': candidate.strategy_id,
                    'final_strategy_version': candidate.version,
                    'deployment_eligible': False,
                    'untouched_holdout_required': outcome['action'] == 'PASS',
                }
            if iteration >= self.max_attempts:
                # Defensive: controller normally returns ARCHIVE on this branch.
                break
            candidate = self.builder.revise(
                previous_candidate=candidate,
                feedback=self._feedback(outcome), attempt_number=iteration + 1)
            if not isinstance(candidate, ResearchCandidate):
                raise TypeError('builder.revise must return ResearchCandidate')

        raise RuntimeError('research loop exhausted without a terminal controller decision')
