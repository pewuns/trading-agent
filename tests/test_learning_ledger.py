import json
import tempfile
import unittest
from pathlib import Path

from learning import LearningLedger


class LearningLedgerTests(unittest.TestCase):
    def test_signal_outcome_and_model_update_events_are_linked_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'learning.jsonl'
            ledger = LearningLedger(str(path))
            signal = {'signal_id': 's-1', 'name': 'BTC', 'direction': 'LONG',
                      'timestamp': '2026-01-01T00:00:00+00:00', 'features': {'rsi': 0.2}}
            self.assertTrue(ledger.record('signal_created', 's-1', signal))
            self.assertFalse(ledger.record('signal_created', 's-1', signal))
            self.assertTrue(ledger.record('outcome_resolved', 's-1', {'net_r': 1.2}))
            self.assertFalse(ledger.record('outcome_resolved', 's-1', {'net_r': 1.2}))
            self.assertTrue(ledger.record('model_update', 's-1:feature', {'signal_id': 's-1'}))
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([row['event'] for row in rows],
                             ['signal_created', 'outcome_resolved', 'model_update'])
            self.assertEqual(rows[1]['signal_id'], rows[2]['signal_id'])


if __name__ == '__main__':
    unittest.main()

class LearningGuardTests(unittest.TestCase):
    def test_feature_model_resets_legacy_weights_after_feature_schema_change(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'legacy-weights.json'
            path.write_text(json.dumps({
                'weights': {'support_resistance': 0.8, 'rsi': 0.5},
                'bias': 0.2, 'n_samples': 120,
            }))
            model = agent.FeatureWeights(str(path))
            self.assertEqual(model.n_samples, 0)
            self.assertIn('support_resistance_reaction', model.weights)
            self.assertNotIn('support_resistance', model.weights)

    def test_legacy_adaptive_threshold_history_is_reset(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'legacy-thresholds.json'
            path.write_text(json.dumps({'BTC': {'threshold': 0.9, 'history': [[0.9, 1.2]]}}))
            model = agent.AdaptiveThreshold(str(path))
            self.assertEqual(model.get_threshold('BTC'), agent.AdaptiveThreshold.DEFAULT)
            self.assertEqual(model.data, {})

    def test_legacy_timeframe_weights_are_reset_after_entry_logic_change(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'legacy-timeframes.json'
            path.write_text(json.dumps({'weights': {'1h': 0.5}, 'update_counts': {'1h': 100}}))
            model = agent.TimeframeWeights(str(path))
            self.assertEqual(model.update_counts['1h'], 0)
            self.assertEqual(model.weights, {tf: cfg['default_weight'] for tf, cfg in agent.TIMEFRAMES.items()})

    def test_legacy_unverified_performance_records_are_excluded_from_kelly(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'legacy-stats.json'
            path.write_text(json.dumps([
                {'outcome': 'win', 'r_multiple': 3.0, 'market': 'GOLD'},
                {'outcome': 'loss', 'r_multiple': -1.0, 'market': 'GOLD'},
            ]))
            stats = agent.PerformanceStats(str(path))
            self.assertIsNone(stats.get_stats(min_samples=2, market='GOLD'))

    def test_feature_update_rejects_non_boolean_label_and_deduplicates_signal(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            model = agent.FeatureWeights(str(Path(directory) / 'weights.json'))
            with self.assertRaises(TypeError):
                model.update({'rsi': 0.2}, 1)
            self.assertTrue(model.update({'rsi': 0.2}, True, update_id='signal-1'))
            before = model.n_samples
            self.assertFalse(model.update({'rsi': 0.2}, True, update_id='signal-1'))
            self.assertEqual(model.n_samples, before)

    def test_adaptive_threshold_rejects_boolean_r_and_invalid_confidence(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            model = agent.AdaptiveThreshold(str(Path(directory) / 'thresholds.json'))
            model.record_outcome('BTC', 0.6, False)
            model.record_outcome('BTC', True, 1.0)
            self.assertNotIn('BTC', model.data)

class LearningIdempotencyTests(unittest.TestCase):
    def test_adaptive_threshold_does_not_double_count_same_signal(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'thresholds.json'
            model = agent.AdaptiveThreshold(str(path))
            self.assertTrue(model.record_outcome('BTC', 0.6, 1.0, update_id='signal-2'))
            self.assertFalse(model.record_outcome('BTC', 0.6, 1.0, update_id='signal-2'))
            self.assertEqual(len(model.data['BTC']['history']), 1)
            restored = agent.AdaptiveThreshold(str(path))
            self.assertFalse(restored.record_outcome('BTC', 0.6, 1.0, update_id='signal-2'))

    def test_performance_stats_deduplicate_by_signal_id(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            stats = agent.PerformanceStats(str(Path(directory) / 'stats.json'))
            self.assertTrue(stats.record('win', 1.0, signal_id='signal-3'))
            self.assertFalse(stats.record('win', 1.0, signal_id='signal-3'))
            self.assertEqual(len(stats.records), 1)

    def test_timeframe_weights_deduplicate_by_signal_id(self):
        import agent
        with tempfile.TemporaryDirectory() as directory:
            weights = agent.TimeframeWeights(str(Path(directory) / 'weights.json'))
            signal = {'signal_id': 'signal-4', 'direction': 'LONG',
                      'timeframe_trends': {'15m': 'UP'}}
            weights.update_from_outcome(signal, 'win')
            count = weights.update_counts['15m']
            weights.update_from_outcome(signal, 'win')
            self.assertEqual(weights.update_counts['15m'], count)

class NearMissPathTests(unittest.TestCase):
    def test_same_candle_tp_and_sl_is_labeled_stop_first_but_unverified_costs_do_not_train(self):
        from datetime import datetime, timedelta
        from types import SimpleNamespace
        from unittest.mock import patch
        import pytz
        import agent
        now = datetime(2026, 12, 3, 12, 0, tzinfo=pytz.utc)
        created = now - timedelta(hours=5)
        tracker = agent.NearMissTracker('/not/a/real/pending.json')
        tracker.data = {'nm-1': {
            'signal_id': 'nm-1', 'name': 'BITCOIN', 'direction': 'LONG',
            'confidence': 0.55, 'entry': 100.0, 'atr': 1.0,
            'features': {'rsi': 0.2}, 'created_at': created.isoformat(),
        }}
        data = {
            'opens': [100.0], 'highs': [103.0], 'lows': [98.0],
            'prices': [101.0], 'volumes': [1000],
            'timestamps': [(created + timedelta(minutes=5)).timestamp()],
        }
        updates = []
        model = SimpleNamespace(n_samples=1, update=lambda *args, **kwargs: updates.append((args, kwargs)) or True)
        with patch.dict(agent.MARKETS, {'BITCOIN': {'symbol': 'BTC'}}), \
                patch.object(agent, 'get_price_data', return_value=(data, 'test')):
            tracker.evaluate(model, now=now)
        self.assertEqual(len(updates), 0)

class OutcomeLearningTargetTests(unittest.TestCase):
    def test_long_target_uses_sign_of_realized_net_r(self):
        import agent
        self.assertEqual(agent.derive_learning_target('LONG', 1.2), (True, 1.0))
        self.assertEqual(agent.derive_learning_target('LONG', -0.5), (False, 0.5))

    def test_short_target_uses_sign_of_realized_net_r(self):
        import agent
        self.assertEqual(agent.derive_learning_target('SHORT', 0.8), (False, 0.8))
        self.assertEqual(agent.derive_learning_target('SHORT', -1.4), (True, 1.0))

    def test_neutral_or_invalid_realized_r_is_not_a_training_sample(self):
        import agent
        self.assertIsNone(agent.derive_learning_target('LONG', 0.05))
        self.assertIsNone(agent.derive_learning_target('LONG', 0.0))
        self.assertIsNone(agent.derive_learning_target('LONG', True))
        self.assertIsNone(agent.derive_learning_target('LONG', float('nan')))
        self.assertIsNone(agent.derive_learning_target('SIDEWAYS', 1.0))
