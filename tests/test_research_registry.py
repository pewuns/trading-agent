import json
import tempfile
import unittest
from pathlib import Path

from experiment_log import ExperimentLog
from strategy_archive import StrategyArchive


class ExperimentLogTests(unittest.TestCase):
    def test_records_every_trial_and_is_idempotent_by_experiment_id(self):
        with tempfile.TemporaryDirectory() as directory:
            log = ExperimentLog(Path(directory))
            trial = {
                'experiment_id': 'exp-001', 'instrument': 'EUR/USD',
                'strategy_id': 'trend_pullback_v1', 'strategy_version': '1.0.0',
                'trial_type': 'parameter_variant', 'status': 'rejected',
                'dataset_fingerprint': 'sha256:abc123', 'data_split': 'research',
                'parameters': {'rsi': 14}, 'rejection_reason': 'negative_oos_expectancy',
            }
            self.assertTrue(log.record_trial(trial))
            self.assertFalse(log.record_trial(trial))
            rows = [json.loads(line) for line in log.path_for('EUR/USD').read_text().splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['status'], 'rejected')
            self.assertEqual(log.summary('EUR/USD')['total_trials'], 1)

    def test_requires_dataset_fingerprint_and_timezone_aware_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            log = ExperimentLog(Path(directory))
            trial = {'experiment_id': 'exp-1', 'instrument': 'GOLD',
                     'strategy_id': 's1', 'strategy_version': '1',
                     'trial_type': 'backtest', 'status': 'completed',
                     'data_split': 'research'}
            with self.assertRaises(ValueError):
                log.record_trial(trial)
            trial['dataset_fingerprint'] = 'sha256:abc'
            trial['created_at'] = '2026-12-06T10:00:00'
            with self.assertRaises(ValueError):
                log.record_trial(trial)

    def test_sealed_holdout_results_cannot_be_written_to_agent_visible_log(self):
        with tempfile.TemporaryDirectory() as directory:
            log = ExperimentLog(Path(directory))
            with self.assertRaises(ValueError):
                log.record_trial({
                    'experiment_id': 'holdout-1', 'instrument': 'DAX',
                    'strategy_id': 's1', 'strategy_version': '1',
                    'trial_type': 'holdout_evaluation', 'status': 'completed',
                    'dataset_fingerprint': 'sha256:holdout', 'data_split': 'sealed_holdout',
                })


class StrategyArchiveTests(unittest.TestCase):
    def test_versions_are_scoped_by_instrument_and_immutable(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = StrategyArchive(Path(directory))
            first = archive.archive_version(
                instrument='EUR/USD', strategy_id='trend_pullback_v1', version='1.0.0',
                parameters={'ema_fast': 20}, source_experiment_id='exp-eu-1',
                source_revision='abc123',
            )
            second = archive.archive_version(
                instrument='GOLD', strategy_id='trend_pullback_v1', version='1.0.0',
                parameters={'ema_fast': 34}, source_experiment_id='exp-gold-1',
                source_revision='def456',
            )
            self.assertNotEqual(first['config_hash'], second['config_hash'])
            self.assertEqual(archive.get_version('EUR/USD', 'trend_pullback_v1', '1.0.0')['parameters'], {'ema_fast': 20})
            self.assertEqual(archive.get_version('GOLD', 'trend_pullback_v1', '1.0.0')['parameters'], {'ema_fast': 34})
            with self.assertRaises(ValueError):
                archive.archive_version(
                    instrument='EUR/USD', strategy_id='trend_pullback_v1', version='1.0.0',
                    parameters={'ema_fast': 50}, source_experiment_id='exp-eu-2',
                    source_revision='ghi789',
                )


    def test_same_immutable_configuration_is_not_duplicated_across_research_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = StrategyArchive(Path(directory))
            first = archive.archive_version(
                instrument='DAX', strategy_id='trend_pullback_v1', version='1.0.0',
                parameters={'min_adx': 22.0}, source_experiment_id='run-1',
                source_revision='commit-a',
            )
            second = archive.archive_version(
                instrument='DAX', strategy_id='trend_pullback_v1', version='1.0.0',
                parameters={'min_adx': 22.0}, source_experiment_id='run-2',
                source_revision='commit-b',
            )
            self.assertEqual(first['config_hash'], second['config_hash'])
            self.assertEqual(len(archive.list_versions('DAX')), 1)

    def test_rejects_path_traversal_in_instrument_key(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = StrategyArchive(Path(directory))
            with self.assertRaises(ValueError):
                archive.archive_version(
                    instrument='../outside', strategy_id='s1', version='1',
                    parameters={}, source_experiment_id='exp-1', source_revision='abc',
                )


if __name__ == '__main__':
    unittest.main()

class ResearchTrackingTests(unittest.TestCase):
    def test_records_each_strategy_fold_and_archives_configs_per_instrument(self):
        from types import SimpleNamespace
        from research_tracking import record_walk_forward_research
        with tempfile.TemporaryDirectory() as directory:
            strategies = [SimpleNamespace(strategy_id='trend_pullback_v1', min_adx=22.0)]
            result = {
                'instrument': 'DAX',
                'candidate_report': {
                    'summary': {'trend_pullback_v1': {'n_trades': 12, 'expectancy_r': 0.2}},
                    'folds': [
                        {'fold': 1, 'test': {'start': 100, 'stop': 200},
                         'strategies': {'trend_pullback_v1': {'n_trades': 6, 'expectancy_r': 0.1}}},
                        {'fold': 2, 'test': {'start': 200, 'stop': 300},
                         'strategies': {'trend_pullback_v1': {'n_trades': 6, 'expectancy_r': 0.3}}},
                    ],
                },
            }
            saved = record_walk_forward_research(
                'DAX', strategies, result, 'sha256:data', 'abc123',
                experiment_root=Path(directory) / 'experiments',
                archive_root=Path(directory) / 'archive', run_id='run-1',
            )
            self.assertEqual(saved['fold_trials_recorded'], 2)
            log = ExperimentLog(Path(directory) / 'experiments')
            rows = log.list_trials('DAX')
            self.assertEqual(len(rows), 3)  # aggregate + both fold trials
            self.assertEqual(sum(row['trial_type'] == 'walk_forward_fold' for row in rows), 2)
            archive = StrategyArchive(Path(directory) / 'archive')
            self.assertEqual(archive.get_version('DAX', 'trend_pullback_v1', '1.0.0')['parameters'], {'min_adx': 22.0})

    def test_rejects_non_sha256_dataset_fingerprint(self):
        from research_tracking import record_walk_forward_research
        with self.assertRaises(ValueError):
            record_walk_forward_research('DAX', [], {'instrument': 'DAX', 'candidate_report': {'folds': [], 'summary': {}}}, 'unknown', 'abc')
