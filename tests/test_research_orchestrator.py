import tempfile
import unittest
from pathlib import Path

from experiment_log import ExperimentLog
from post_backtest_critic import PostBacktestCritic, RejectReviseController
from research_orchestrator import ResearchCandidate, ResearchOrchestrator
from strategy_archive import StrategyArchive


PASS = {'expectancy_r': 0.2, 'profit_factor': 1.2, 'max_drawdown_r': 8,
        'wfe': 0.8, 'wfe_pass_ratio': 0.75, 'positive_fold_ratio': 0.75,
        'costs_complete': True}
REVISE = {'expectancy_r': -0.02, 'profit_factor': 0.95, 'max_drawdown_r': 8,
          'wfe': 0.4, 'wfe_pass_ratio': 0.25, 'positive_fold_ratio': 0.5,
          'costs_complete': True}


class SequenceBuilder:
    def __init__(self, candidates):
        self.candidates = list(candidates)
        self.feedback = []

    def build_initial(self, *, instrument, hypothesis_id, context):
        return self.candidates.pop(0)

    def revise(self, *, previous_candidate, feedback, attempt_number):
        self.feedback.append(feedback)
        return self.candidates.pop(0)


class ResearchOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.log = ExperimentLog(root / 'experiments')
        self.archive = StrategyArchive(root / 'archive')
        self.controller = RejectReviseController(experiment_log=self.log, critic=PostBacktestCritic())

    def tearDown(self):
        self.tmp.cleanup()

    def candidate(self, version, params=None):
        return ResearchCandidate(strategy_id='candidate_v1', version=version,
                                 parameters=params or {'period': 10 + int(version.split('.')[1])}, rationale='private builder rationale')

    def run_loop(self, builder, metrics, *, data_split='validation'):
        return ResearchOrchestrator(builder=builder, evaluator=lambda candidate: metrics.pop(0),
                                    controller=self.controller, archive=self.archive).run_hypothesis(
            instrument='EUR/USD', hypothesis_id='hyp-1', dataset_fingerprint='sha256:' + 'a' * 64,
            source_revision='abc123', context={'development_data_only': True}, data_split=data_split)

    def test_initial_candidate_passes_and_is_archived_and_logged(self):
        builder = SequenceBuilder([self.candidate('1.0.0')])
        result = self.run_loop(builder, [dict(PASS)])
        self.assertEqual(result['action'], 'PASS')
        self.assertEqual(result['attempts'], 1)
        self.assertEqual(len(self.log.list_trials('EUR/USD')), 1)
        self.assertEqual(len(self.archive.list_versions('EUR/USD')), 1)
        self.assertEqual(self.log.list_trials('EUR/USD')[0]['strategy_version'], '1.0.0')

    def test_revise_then_pass_uses_new_immutable_version_and_sanitized_feedback(self):
        builder = SequenceBuilder([self.candidate('1.0.0'), self.candidate('1.1.0', {'period': 11})])
        result = self.run_loop(builder, [dict(REVISE), dict(PASS)])
        self.assertEqual(result['action'], 'PASS')
        self.assertEqual(result['attempts'], 2)
        self.assertEqual([x['strategy_version'] for x in self.log.list_trials('EUR/USD')], ['1.0.0', '1.1.0'])
        self.assertEqual(len(self.archive.list_versions('EUR/USD')), 2)
        self.assertNotIn('rationale', builder.feedback[0])
        self.assertNotIn('raw_trades', builder.feedback[0])
        self.assertIn('reasons', builder.feedback[0])

    def test_third_failed_attempt_archives_hypothesis_and_stops(self):
        builder = SequenceBuilder([self.candidate('1.0.0'), self.candidate('1.1.0'), self.candidate('1.2.0')])
        result = self.run_loop(builder, [dict(REVISE), dict(REVISE), dict(REVISE)])
        self.assertEqual(result['action'], 'ARCHIVE')
        self.assertEqual(result['attempts'], 3)
        self.assertEqual(len(self.log.list_trials('EUR/USD')), 3)
        self.assertEqual(len(self.archive.list_versions('EUR/USD')), 3)

    def test_hard_reject_is_terminal_without_calling_revision(self):
        builder = SequenceBuilder([self.candidate('1.0.0'), self.candidate('1.1.0')])
        hard = dict(PASS, expectancy_r=-0.5, profit_factor=0.4, max_drawdown_r=40)
        result = self.run_loop(builder, [hard])
        self.assertEqual(result['action'], 'REJECT')
        self.assertEqual(len(builder.feedback), 0)
        self.assertEqual(len(self.log.list_trials('EUR/USD')), 1)

    def test_incomplete_costs_prevent_pass_even_when_metrics_are_strong(self):
        builder = SequenceBuilder([self.candidate('1.0.0'), self.candidate('1.1.0')])
        incomplete = dict(PASS, costs_complete=False)
        result = self.run_loop(builder, [incomplete, dict(PASS)])
        self.assertEqual(result['action'], 'PASS')
        self.assertEqual(result['attempts'], 2)
        self.assertIn('execution_costs_incomplete', builder.feedback[0]['reasons'])

    def test_backtest_error_is_recorded_as_failed_attempt(self):
        builder = SequenceBuilder([self.candidate('1.0.0')])
        def broken_evaluator(candidate):
            raise TimeoutError('simulated evaluator timeout')
        orchestrator = ResearchOrchestrator(builder=builder, evaluator=broken_evaluator,
                                             controller=self.controller, archive=self.archive)
        with self.assertRaises(TimeoutError):
            orchestrator.run_hypothesis(
                instrument='EUR/USD', hypothesis_id='hyp-1',
                dataset_fingerprint='sha256:' + 'a' * 64, source_revision='abc123',
                context={}, data_split='validation')
        row = self.log.list_trials('EUR/USD')[0]
        self.assertEqual(row['status'], 'failed')
        self.assertEqual(row['action'], 'ERROR')
        self.assertIn('TimeoutError', row['rejection_reason'])

    def test_revision_must_change_version_and_configuration(self):
        builder = SequenceBuilder([self.candidate('1.0.0'), self.candidate('1.0.0')])
        with self.assertRaises(ValueError):
            self.run_loop(builder, [dict(REVISE), dict(PASS)])

    def test_sealed_holdout_and_paper_splits_are_not_accepted(self):
        builder = SequenceBuilder([self.candidate('1.0.0')])
        for split in ('sealed_holdout', 'paper', 'walk_forward'):
            with self.subTest(split=split), self.assertRaises(ValueError):
                self.run_loop(builder, [dict(PASS)], data_split=split)


if __name__ == '__main__':
    unittest.main()
