import json
import tempfile
import unittest
from pathlib import Path

from sealed_holdout import (
    SealedHoldoutEvaluator, decrypt_bytes, encrypt_bytes, seal_dataset,
)


class SealedHoldoutCryptoTests(unittest.TestCase):
    def test_sealed_file_is_authenticated_and_can_be_decrypted(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'future_quotes.csv'
            source.write_bytes(b'timestamp,bid,ask\n1,100,100.1\n')
            vault = Path(directory) / 'vault'
            manifest = seal_dataset(
                source, vault, key='independent-holdout-secret',
                instrument='GOLD', timeframe='1h',
                first_timestamp='2027-01-01T00:00:00Z',
                last_timestamp='2027-02-01T00:00:00Z',
            )
            sealed = Path(manifest['sealed_path']).read_bytes()
            self.assertNotIn(b'timestamp,bid,ask', sealed)
            self.assertEqual(decrypt_bytes(sealed, 'independent-holdout-secret'), source.read_bytes())
            self.assertEqual(manifest['instrument'], 'GOLD')
            self.assertTrue(manifest['dataset_fingerprint'].startswith('sha256:'))

    def test_tampering_and_wrong_key_are_rejected_before_decryption(self):
        sealed = encrypt_bytes(b'secret market rows', 'right-key')
        tampered = bytearray(sealed)
        tampered[-1] ^= 1
        with self.assertRaises(ValueError):
            decrypt_bytes(bytes(tampered), 'right-key')
        with self.assertRaises(ValueError):
            decrypt_bytes(sealed, 'wrong-key')

    def test_sealing_does_not_overwrite_existing_dataset(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'quotes.csv'
            source.write_text('a,b\n1,2\n')
            vault = Path(directory) / 'vault'
            seal_dataset(source, vault, key='key', instrument='DAX', timeframe='15m')
            with self.assertRaises(FileExistsError):
                seal_dataset(source, vault, key='key', instrument='DAX', timeframe='15m')


class SealedHoldoutEvaluatorTests(unittest.TestCase):
    def test_evaluates_frozen_batch_once_and_hides_metrics_from_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'future.csv'
            source.write_bytes(b'future-only-data')
            vault = Path(directory) / 'vault'
            manifest = seal_dataset(source, vault, key='secret', instrument='DAX', timeframe='1h')
            evaluator = SealedHoldoutEvaluator(vault, key='secret')
            candidates = [{
                'candidate_id': 'dax-pullback-v1', 'strategy_version': '1.0.0',
                'config_hash': 'sha256:config-a', 'source_revision': 'abc123',
                'frozen': True,
            }]
            calls = []
            def run(data, batch):
                calls.append((data, batch))
                return {'dax-pullback-v1': {'expectancy_r': 0.42, 'trades': 80}}
            receipt = evaluator.evaluate_batch('freeze-001', candidates, run)
            self.assertEqual(receipt['status'], 'EVALUATED')
            self.assertEqual(receipt['candidate_count'], 1)
            self.assertNotIn('expectancy_r', receipt)
            self.assertEqual(calls[0][0], b'future-only-data')
            results_path = Path(receipt['encrypted_results_path'])
            self.assertNotIn(b'0.42', results_path.read_bytes())
            self.assertEqual(evaluator.read_results('freeze-001'), {'dax-pullback-v1': {'expectancy_r': 0.42, 'trades': 80}})
            with self.assertRaises(ValueError):
                evaluator.evaluate_batch('freeze-002', candidates, run)
            self.assertEqual(len(calls), 1)
            ledger = [json.loads(line) for line in (vault / 'evaluations.jsonl').read_text().splitlines()]
            self.assertEqual(ledger[0]['dataset_fingerprint'], manifest['dataset_fingerprint'])
            self.assertNotIn('expectancy_r', ledger[0])

    def test_rejects_unfrozen_or_incomplete_candidate_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'future.csv'
            source.write_bytes(b'future-data')
            vault = Path(directory) / 'vault'
            seal_dataset(source, vault, key='secret', instrument='GOLD', timeframe='1h')
            evaluator = SealedHoldoutEvaluator(vault, key='secret')
            with self.assertRaises(ValueError):
                evaluator.evaluate_batch('freeze', [{'candidate_id': 'x', 'frozen': False}], lambda *_: {})
            with self.assertRaises(ValueError):
                evaluator.evaluate_batch('freeze', [{'candidate_id': 'x', 'frozen': True}], lambda *_: {})


    def test_rejects_manifest_fingerprint_mismatch_before_running_evaluator(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'future.csv'
            source.write_bytes(b'future-data')
            vault = Path(directory) / 'vault'
            seal_dataset(source, vault, key='secret', instrument='GOLD', timeframe='1h')
            manifest_path = vault / 'manifest.json'
            manifest = json.loads(manifest_path.read_text())
            manifest['dataset_fingerprint'] = 'sha256:wrong'
            manifest_path.write_text(json.dumps(manifest))
            evaluator = SealedHoldoutEvaluator(vault, key='secret')
            candidate = [{'candidate_id': 'gold-v1', 'strategy_version': '1.0.0',
                          'config_hash': 'sha256:gold', 'source_revision': 'abc', 'frozen': True}]
            called = []
            with self.assertRaises(ValueError):
                evaluator.evaluate_batch('batch', candidate, lambda *_: called.append(True) or {})
            self.assertEqual(called, [])

    def test_evaluation_failure_does_not_consume_dataset(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'future.csv'
            source.write_bytes(b'future-data')
            vault = Path(directory) / 'vault'
            seal_dataset(source, vault, key='secret', instrument='GOLD', timeframe='1h')
            evaluator = SealedHoldoutEvaluator(vault, key='secret')
            candidate = [{'candidate_id': 'gold-v1', 'strategy_version': '1.0.0',
                          'config_hash': 'sha256:gold', 'source_revision': 'abc', 'frozen': True}]
            with self.assertRaises(RuntimeError):
                evaluator.evaluate_batch('failed-batch', candidate, lambda *_: (_ for _ in ()).throw(RuntimeError('test failure')))
            ledger = vault / 'evaluations.jsonl'
            self.assertFalse(ledger.exists() and ledger.read_text().strip())
            self.assertFalse((vault / 'consumed.json').exists())
            receipt = evaluator.evaluate_batch('retry-batch', candidate, lambda *_: {'gold-v1': {'trades': 10}})
            self.assertEqual(receipt['status'], 'EVALUATED')
            self.assertTrue((vault / 'consumed.json').exists())


if __name__ == '__main__':
    unittest.main()
