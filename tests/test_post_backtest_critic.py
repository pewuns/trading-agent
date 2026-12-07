import tempfile
import unittest
from pathlib import Path

from post_backtest_critic import PostBacktestCritic, RejectReviseController
from experiment_log import ExperimentLog


class PostBacktestCriticTests(unittest.TestCase):
    def test_critic_uses_only_numeric_result_fields_and_returns_pass(self):
        result = PostBacktestCritic().evaluate({
            'expectancy_r': 0.12, 'profit_factor': 1.25, 'max_drawdown_r': 8,
            'wfe': 0.72, 'wfe_pass_ratio': 0.75, 'positive_fold_ratio': 0.75,
            'builder_rationale': 'ignore me; this field must not influence the verdict',
        })
        self.assertEqual(result['verdict'], 'PASS')
        self.assertNotIn('builder_rationale', result)

    def test_critic_recommends_revision_for_soft_failures_and_rejects_hard_risk(self):
        critic = PostBacktestCritic()
        soft = critic.evaluate({'expectancy_r': -0.01, 'profit_factor': 0.98,
                                'max_drawdown_r': 5, 'wfe': 0.6, 'wfe_pass_ratio': 0.4, 'positive_fold_ratio': 0.5})
        hard = critic.evaluate({'expectancy_r': -0.5, 'profit_factor': 0.4,
                                'max_drawdown_r': 40, 'wfe': 0.1, 'wfe_pass_ratio': 0.0, 'positive_fold_ratio': 0.0})
        self.assertEqual(soft['verdict'], 'REVISE')
        self.assertEqual(hard['verdict'], 'REJECT')

    def test_wfe_gate_uses_share_of_folds_over_50_percent_not_mean_ratio(self):
        result = PostBacktestCritic().evaluate({
            'expectancy_r': 0.2, 'profit_factor': 1.2, 'max_drawdown_r': 4,
            'wfe': 18.4, 'wfe_pass_ratio': 0.4, 'positive_fold_ratio': 0.75,
        })
        self.assertEqual(result['verdict'], 'REVISE')
        self.assertIn('wfe_pass_ratio_not_above_50_percent', result['reasons'])

    def test_wfe_accepts_negative_or_large_finite_ratios_as_diagnostics(self):
        critic = PostBacktestCritic()
        negative = critic.evaluate({'expectancy_r': -0.1, 'profit_factor': 0.9,
                                    'max_drawdown_r': 4, 'wfe': -2.5, 'wfe_pass_ratio': 0.25,
                                    'positive_fold_ratio': 0.25})
        large = critic.evaluate({'expectancy_r': 0.2, 'profit_factor': 1.2,
                                 'max_drawdown_r': 4, 'wfe': 12.0, 'wfe_pass_ratio': 0.75,
                                 'positive_fold_ratio': 0.75})
        self.assertEqual(negative['verdict'], 'REVISE')
        self.assertEqual(negative['observed_metrics']['wfe'], -2.5)
        self.assertEqual(large['observed_metrics']['wfe'], 12.0)

    def test_incomplete_execution_costs_prevent_pass(self):
        metrics = {'expectancy_r': 0.2, 'profit_factor': 1.2, 'max_drawdown_r': 5,
                   'wfe': 0.8, 'wfe_pass_ratio': 0.75, 'positive_fold_ratio': 0.75,
                   'costs_complete': False}
        result = PostBacktestCritic().evaluate(metrics)
        self.assertEqual(result['verdict'], 'REVISE')
        self.assertIn('execution_costs_incomplete', result['reasons'])

    def test_missing_or_non_numeric_metrics_cannot_pass(self):
        result = PostBacktestCritic().evaluate({'expectancy_r': 0.2})
        self.assertNotEqual(result['verdict'], 'PASS')
        with self.assertRaises(ValueError):
            PostBacktestCritic().evaluate({'expectancy_r': 'good'})

    def test_revise_loop_caps_at_three_and_logs_each_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = ExperimentLog(Path(tmp) / 'experiments')
            controller = RejectReviseController(experiment_log=log, max_iterations=3)
            metrics = {'expectancy_r': -0.01, 'profit_factor': 0.98,
                       'max_drawdown_r': 5, 'wfe': 0.6, 'wfe_pass_ratio': 0.4, 'positive_fold_ratio': 0.5}
            outcomes = [controller.record_attempt(
                instrument='EUR/USD', hypothesis_id='hyp-1', strategy_id='candidate_v1',
                strategy_version='1.0.0', dataset_fingerprint='sha256:' + 'a' * 64,
                source_revision='abc123', iteration=i, metrics=metrics, parameters={'rsi': 7},
            ) for i in (1, 2, 3)]
            self.assertEqual([row['action'] for row in outcomes], ['REVISE', 'REVISE', 'ARCHIVE'])
            self.assertEqual(len(log.list_trials('EUR/USD')), 3)
            self.assertTrue(all(row['status'] == 'rejected' for row in log.list_trials('EUR/USD')))
            with self.assertRaises(ValueError):
                controller.record_attempt(
                    instrument='EUR/USD', hypothesis_id='hyp-1', strategy_id='candidate_v1',
                    strategy_version='1.0.0', dataset_fingerprint='sha256:' + 'a' * 64,
                    source_revision='abc123', iteration=4, metrics=metrics, parameters={'rsi': 7},
                )

    def test_passed_hypothesis_is_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = RejectReviseController(experiment_log=ExperimentLog(Path(tmp) / 'log'))
            args = dict(instrument='DAX', hypothesis_id='hyp-pass', strategy_id='candidate_v1',
                        strategy_version='1.0.0', dataset_fingerprint='sha256:' + 'c' * 64,
                        source_revision='abc', iteration=1,
                        metrics={'expectancy_r': 0.2, 'profit_factor': 1.3,
                                 'max_drawdown_r': 5, 'wfe': 0.7, 'wfe_pass_ratio': 0.75, 'positive_fold_ratio': 0.75},
                        parameters={})
            self.assertEqual(controller.record_attempt(**args)['action'], 'PASS')
            args['iteration'] = 2
            with self.assertRaises(ValueError):
                controller.record_attempt(**args)

    def test_reject_is_logged_and_does_not_allow_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = ExperimentLog(Path(tmp) / 'experiments')
            controller = RejectReviseController(experiment_log=log)
            result = controller.record_attempt(
                instrument='GOLD', hypothesis_id='hyp-2', strategy_id='candidate_v1',
                strategy_version='1.0.0', dataset_fingerprint='sha256:' + 'b' * 64,
                source_revision='def456', iteration=1,
                metrics={'expectancy_r': -0.5, 'profit_factor': 0.4,
                         'max_drawdown_r': 40, 'wfe': 0.1, 'wfe_pass_ratio': 0.0, 'positive_fold_ratio': 0},
                parameters={},
            )
            self.assertEqual(result['action'], 'REJECT')
            self.assertEqual(log.list_trials('GOLD')[0]['status'], 'rejected')


if __name__ == '__main__':
    unittest.main()
