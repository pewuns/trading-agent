"""Blind, results-only strategy critique and bounded hypothesis revision loop.

The critic deliberately accepts metrics only. Builder rationale, prompts and
agent explanations are neither read nor copied into its decision record.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

from experiment_log import ExperimentLog


class PostBacktestCritic:
    METRICS = ('expectancy_r', 'profit_factor', 'max_drawdown_r', 'wfe',
               'wfe_pass_ratio', 'positive_fold_ratio')

    def __init__(self, *, min_expectancy_r: float = 0.0, min_profit_factor: float = 1.0,
                 max_drawdown_r: float = 20.0, min_wfe_pass_ratio: float = 0.50,
                 min_positive_fold_ratio: float = 0.50, hard_drawdown_r: float = 30.0,
                 hard_min_profit_factor: float = 0.50, hard_min_expectancy_r: float = -0.25):
        self.thresholds = {
            'min_expectancy_r': float(min_expectancy_r),
            'min_profit_factor': float(min_profit_factor),
            'max_drawdown_r': float(max_drawdown_r),
            'min_wfe_pass_ratio': float(min_wfe_pass_ratio),
            'min_positive_fold_ratio': float(min_positive_fold_ratio),
            'hard_drawdown_r': float(hard_drawdown_r),
            'hard_min_profit_factor': float(hard_min_profit_factor),
            'hard_min_expectancy_r': float(hard_min_expectancy_r),
        }
        if self.thresholds['hard_drawdown_r'] <= self.thresholds['max_drawdown_r']:
            raise ValueError('hard_drawdown_r must exceed max_drawdown_r')

    def evaluate(self, results: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(results, Mapping):
            raise TypeError('results must be a mapping of backtest metrics')
        metrics = {}
        missing = []
        for name in self.METRICS:
            value = results.get(name)
            if value is None:
                missing.append(name)
                continue
            if isinstance(value, bool):
                raise ValueError(f'{name} must be numeric, not boolean')
            try:
                value = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f'{name} must be numeric') from exc
            if not math.isfinite(value):
                raise ValueError(f'{name} must be finite')
            metrics[name] = value
        if 'max_drawdown_r' in metrics and metrics['max_drawdown_r'] < 0:
            raise ValueError('max_drawdown_r must be non-negative')
        if 'positive_fold_ratio' in metrics and not 0 <= metrics['positive_fold_ratio'] <= 1:
            raise ValueError('positive_fold_ratio must be between 0 and 1')
        if 'wfe_pass_ratio' in metrics and not 0 <= metrics['wfe_pass_ratio'] <= 1:
            raise ValueError('wfe_pass_ratio must be between 0 and 1')
        # WFE is a diagnostic ratio: negative OOS expectancy or a small positive
        # IS denominator can legitimately produce values below 0 or above 10.
        # Finiteness is enforced above; the PASS gate uses wfe_pass_ratio.

        costs_complete = results.get('costs_complete')
        if costs_complete is not None and not isinstance(costs_complete, bool):
            raise ValueError('costs_complete must be a boolean')

        hard_reasons = []
        if metrics.get('max_drawdown_r', 0) > self.thresholds['hard_drawdown_r']:
            hard_reasons.append('drawdown_exceeds_hard_limit')
        if metrics.get('profit_factor', math.inf) < self.thresholds['hard_min_profit_factor']:
            hard_reasons.append('profit_factor_below_hard_floor')
        if metrics.get('expectancy_r', math.inf) < self.thresholds['hard_min_expectancy_r']:
            hard_reasons.append('expectancy_below_hard_floor')
        if hard_reasons:
            verdict = 'REJECT'
            reasons = hard_reasons
        else:
            reasons = []
            if missing:
                reasons.extend(f'missing_{name}' for name in missing)
            checks = (
                ('expectancy_r', lambda x: x > self.thresholds['min_expectancy_r'], 'expectancy_not_positive'),
                ('profit_factor', lambda x: x > self.thresholds['min_profit_factor'], 'profit_factor_not_above_one'),
                ('max_drawdown_r', lambda x: x <= self.thresholds['max_drawdown_r'], 'drawdown_above_soft_limit'),
                ('wfe_pass_ratio', lambda x: x > self.thresholds['min_wfe_pass_ratio'],
                 'wfe_pass_ratio_not_above_50_percent'),
                ('positive_fold_ratio', lambda x: x >= self.thresholds['min_positive_fold_ratio'], 'too_few_positive_folds'),
            )
            for name, predicate, reason in checks:
                if name in metrics and not predicate(metrics[name]):
                    reasons.append(reason)
            if costs_complete is False:
                reasons.append('execution_costs_incomplete')
            verdict = 'PASS' if not reasons else 'REVISE'
        return {
            'verdict': verdict,
            'reasons': reasons,
            'observed_metrics': metrics,
            'missing_metrics': missing,
            'thresholds': dict(self.thresholds),
            'critic_input_scope': 'backtest_metrics_only',
            'costs_complete': costs_complete,
        }


class RejectReviseController:
    """Record each hypothesis attempt and enforce a hard revision cap."""

    def __init__(self, *, experiment_log: ExperimentLog | None = None,
                 max_iterations: int = 3, critic: PostBacktestCritic | None = None):
        if not isinstance(max_iterations, int) or max_iterations < 1:
            raise ValueError('max_iterations must be a positive integer')
        self.experiment_log = experiment_log or ExperimentLog()
        self.max_iterations = max_iterations
        self.critic = critic or PostBacktestCritic()

    def record_attempt(self, *, instrument: str, hypothesis_id: str, strategy_id: str,
                       strategy_version: str, dataset_fingerprint: str, source_revision: str,
                       iteration: int, metrics: Mapping[str, Any], parameters: Mapping[str, Any],
                       data_split: str = 'walk_forward') -> dict[str, Any]:
        if not hypothesis_id or not instrument or not strategy_id or not strategy_version:
            raise ValueError('instrument, hypothesis_id, strategy_id and strategy_version are required')
        if not dataset_fingerprint.startswith('sha256:') or not source_revision:
            raise ValueError('SHA-256 dataset fingerprint and source revision are required')
        if not isinstance(parameters, Mapping):
            raise ValueError('parameters must be a mapping')
        if not isinstance(iteration, int) or iteration < 1 or iteration > self.max_iterations:
            raise ValueError(f'iteration must be between 1 and {self.max_iterations}')
        previous = [row for row in self.experiment_log.list_trials(instrument)
                    if row.get('hypothesis_id') == hypothesis_id]
        if any(row.get('action') in ('PASS', 'REJECT', 'ARCHIVE') for row in previous):
            raise ValueError('hypothesis is terminal and cannot be revised or re-evaluated')
        expected = max((int(row.get('iteration', 0)) for row in previous), default=0) + 1
        if iteration != expected:
            raise ValueError(f'iterations must be sequential; expected {expected}')

        critique = self.critic.evaluate(metrics)
        if critique['verdict'] == 'PASS':
            action = 'PASS'
        elif critique['verdict'] == 'REJECT':
            action = 'REJECT'
        elif iteration >= self.max_iterations:
            action = 'ARCHIVE'
            critique['reasons'].append('maximum_revision_iterations_reached')
        else:
            action = 'REVISE'
        experiment_id = f'{hypothesis_id}:attempt:{iteration}'
        self.experiment_log.record_trial({
            'experiment_id': experiment_id,
            'instrument': instrument,
            'strategy_id': strategy_id,
            'strategy_version': strategy_version,
            'trial_type': 'post_backtest_critic_attempt',
            'status': 'completed' if action == 'PASS' else 'rejected',
            'dataset_fingerprint': dataset_fingerprint,
            'data_split': data_split,
            'parameters': dict(parameters),
            'metrics': critique['observed_metrics'],
            'hypothesis_id': hypothesis_id,
            'iteration': iteration,
            'action': action,
            'rejection_reason': ';'.join(critique['reasons']) or None,
            'critic': {key: value for key, value in critique.items()
                       if key != 'observed_metrics'},
            'source_revision': source_revision,
        })
        return {'hypothesis_id': hypothesis_id, 'iteration': iteration,
                'action': action, 'critique': critique,
                'experiment_id': experiment_id,
                'revisions_remaining': max(0, self.max_iterations - iteration)
                if action == 'REVISE' else 0}
