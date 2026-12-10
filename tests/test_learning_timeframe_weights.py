import json
import tempfile
import unittest
from pathlib import Path

from learning.timeframe_weights import TimeframeWeights


class TimeframeWeightsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp_dir.name) / "weights.json")
        self.timeframes = {
            "15m": {"default_weight": 0.4},
            "1h": {"default_weight": 0.6},
        }

        class Logger:
            def __init__(self):
                self.infos = []
                self.warnings = []
                self.errors = []

            def info(self, message):
                self.infos.append(message)

            def warning(self, message):
                self.warnings.append(message)

            def error(self, message):
                self.errors.append(message)

        self.logger = Logger()
        self.model = TimeframeWeights(
            self.path, self.timeframes, self.logger, sqrt_fn=lambda value: value ** 0.5
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_missing_file_uses_configured_default_weights(self):
        self.assertEqual(self.model.weights, {"15m": 0.4, "1h": 0.6})
        self.assertEqual(self.model.update_counts, {"15m": 0, "1h": 0})

    def test_win_reinforces_aligned_trend_and_normalizes_weights(self):
        self.model.update_from_outcome(
            {"signal_id": "s1", "direction": "LONG",
             "timeframe_trends": {"15m": "UP", "1h": "DOWN"}},
            "win",
        )
        self.assertAlmostEqual(self.model.weights["15m"], 0.43 / 1.015)
        self.assertAlmostEqual(self.model.weights["1h"], 0.585 / 1.015)
        self.assertEqual(self.model.update_counts, {"15m": 1, "1h": 1})

    def test_loss_reverses_alignment_reward_and_ignores_unknown_timeframes(self):
        self.model.update_from_outcome(
            {"direction": "SHORT",
             "timeframe_trends": {"15m": "DOWN", "unknown": "DOWN"}},
            "loss",
        )
        self.assertAlmostEqual(self.model.weights["15m"], 0.37 / 0.97)
        self.assertAlmostEqual(self.model.weights["1h"], 0.6 / 0.97)
        self.assertEqual(self.model.update_counts["15m"], 1)
        self.assertNotIn("unknown", self.model.weights)

    def test_non_win_loss_outcome_does_not_change_or_persist_state(self):
        self.model.update_from_outcome(
            {"signal_id": "s2", "direction": "LONG",
             "timeframe_trends": {"15m": "UP"}},
            "timeout",
        )
        self.assertEqual(self.model.weights, {"15m": 0.4, "1h": 0.6})
        self.assertFalse(Path(self.path).exists())

    def test_duplicate_signal_id_is_ignored_after_reload(self):
        signal = {"signal_id": "s3", "direction": "LONG",
                  "timeframe_trends": {"15m": "UP"}}
        self.model.update_from_outcome(signal, "win")
        before = dict(self.model.weights)
        restored = TimeframeWeights(
            self.path, self.timeframes, self.logger, sqrt_fn=lambda value: value ** 0.5
        )
        restored.update_from_outcome(signal, "win")
        self.assertEqual(restored.weights, before)
        self.assertEqual(restored.update_counts["15m"], 1)

    def test_schema_mismatch_resets_weights_and_counts(self):
        Path(self.path).write_text(json.dumps({
            "schema_version": 1, "weights": {"15m": 0.9},
            "update_counts": {"15m": 99},
        }))
        restored = TimeframeWeights(
            self.path, self.timeframes, self.logger, sqrt_fn=lambda value: value ** 0.5
        )
        self.assertEqual(restored.weights, {"15m": 0.4, "1h": 0.6})
        self.assertEqual(restored.update_counts, {"15m": 0, "1h": 0})
        self.assertTrue(self.logger.infos)

    def test_weight_bounds_and_processed_id_retention_are_preserved(self):
        self.model.weights = {"15m": 0.05, "1h": 0.95}
        self.model.update_from_outcome(
            {"signal_id": "s4", "direction": "SHORT",
             "timeframe_trends": {"15m": "UP"}},
            "win",
        )
        self.assertGreaterEqual(self.model.weights["15m"], 0.05)
        self.assertLessEqual(self.model.weights["15m"], 0.5)
        self.assertIn("s4", self.model.processed_update_ids)
        with open(self.path, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["schema_version"], 2)
        self.assertEqual(payload["processed_update_ids"], ["s4"])


if __name__ == "__main__":
    unittest.main()
