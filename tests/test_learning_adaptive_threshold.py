import json
import math
import tempfile
import unittest
from pathlib import Path

from learning.adaptive_threshold import AdaptiveThreshold


class AdaptiveThresholdTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp_dir.name) / "thresholds.json")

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
        self.model = AdaptiveThreshold(
            self.path,
            self.logger,
            default_threshold=0.55,
            min_samples=5,
            isfinite_fn=math.isfinite,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_missing_file_starts_with_empty_history_and_default_threshold(self):
        self.assertEqual(self.model.data, {})
        self.assertEqual(self.model.get_threshold("BTC"), 0.55)

    def test_schema_mismatch_resets_legacy_history(self):
        Path(self.path).write_text(json.dumps({
            "BTC": {"threshold": 0.9, "history": [[0.9, 1.2]]},
        }))
        restored = AdaptiveThreshold(
            self.path, self.logger, 0.55, 5, math.isfinite
        )
        self.assertEqual(restored.data, {})
        self.assertEqual(restored.processed_update_ids, set())
        self.assertTrue(self.logger.infos)

    def test_current_schema_load_filters_boolean_r_and_restores_processed_ids(self):
        Path(self.path).write_text(json.dumps({
            "BTC": {"threshold": 0.7, "history": [
                [0.6, 1.0], [0.7, True], [0.8, -0.5],
            ]},
            "_meta": {"schema_version": 2, "processed_update_ids": ["s-1"]},
        }))
        restored = AdaptiveThreshold(
            self.path, self.logger, 0.55, 5, math.isfinite
        )
        self.assertEqual(restored.data["BTC"]["history"], [[0.6, 1.0], [0.8, -0.5]])
        self.assertEqual(restored.processed_update_ids, {"s-1"})

    def test_get_threshold_uses_learned_value_only_after_minimum_samples(self):
        self.model.data["BTC"] = {
            "threshold": 0.8,
            "history": [[0.6, 1.0]] * 4,
        }
        self.assertEqual(self.model.get_threshold("BTC"), 0.55)
        self.model.data["BTC"]["history"].append([0.7, 1.0])
        self.assertEqual(self.model.get_threshold("BTC"), 0.8)

    def test_record_outcome_recalibrates_at_first_profitable_confidence_cutoff(self):
        samples = [
            (0.5, -1.0),
            (0.6, 0.2),
            (0.7, 0.2),
            (0.8, 0.2),
            (0.9, 0.2),
            (0.6, 0.2),
        ]
        for index, (confidence, realized_r) in enumerate(samples):
            self.assertTrue(
                self.model.record_outcome(
                    "BTC", confidence, realized_r, update_id=f"s-{index}"
                )
            )
        self.assertEqual(self.model.data["BTC"]["threshold"], 0.6)
        self.assertEqual(len(self.model.data["BTC"]["history"]), 6)

    def test_invalid_confidence_and_realized_r_are_rejected_without_state(self):
        invalid = [
            (True, 1.0),
            (0.6, True),
            (float("nan"), 1.0),
            (0.6, float("inf")),
            (-0.1, 1.0),
            (1.1, 1.0),
        ]
        for confidence, realized_r in invalid:
            with self.subTest(confidence=confidence, realized_r=realized_r):
                self.assertFalse(
                    self.model.record_outcome("BTC", confidence, realized_r)
                )
        self.assertEqual(self.model.data, {})
        self.assertFalse(Path(self.path).exists())

    def test_duplicate_signal_id_is_rejected_after_reload(self):
        self.assertTrue(
            self.model.record_outcome("BTC", 0.7, 1.0, update_id="s-10")
        )
        restored = AdaptiveThreshold(
            self.path, self.logger, 0.55, 5, math.isfinite
        )
        self.assertFalse(
            restored.record_outcome("BTC", 0.7, 1.0, update_id="s-10")
        )
        self.assertEqual(len(restored.data["BTC"]["history"]), 1)

    def test_history_is_limited_to_last_200_samples(self):
        self.model.data["BTC"] = {
            "threshold": 0.55,
            "history": [[0.5, 0.1]] * 200,
        }
        self.model.record_outcome("BTC", 0.9, 1.0)
        self.assertEqual(len(self.model.data["BTC"]["history"]), 200)
        self.assertEqual(self.model.data["BTC"]["history"][-1], [0.9, 1.0])

    def test_saved_state_keeps_schema_and_processed_id_cap_format(self):
        self.model.record_outcome("BTC", 0.7, 1.0, update_id="s-11")
        with open(self.path, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["_meta"]["schema_version"], 2)
        self.assertEqual(payload["_meta"]["processed_update_ids"], ["s-11"])


if __name__ == "__main__":
    unittest.main()
