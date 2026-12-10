import json
import math
import tempfile
import unittest
from pathlib import Path

from learning.feature_weights import FeatureWeights


class FeatureWeightsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp_dir.name) / "feature_weights.json")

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
        self.model = FeatureWeights(
            self.path,
            self.logger,
            min_samples=3,
            exp_fn=math.exp,
            isfinite_fn=math.isfinite,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_initial_state_contains_all_feature_names_and_is_not_ready(self):
        self.assertEqual(set(self.model.weights), set(FeatureWeights.FEATURE_NAMES))
        self.assertEqual(self.model.n_samples, 0)
        self.assertFalse(self.model.is_ready())

    def test_model_becomes_ready_at_injected_sample_threshold(self):
        self.model.n_samples = 3
        self.assertTrue(self.model.is_ready())

    def test_prediction_uses_logistic_probability_and_clamps_extreme_logits(self):
        self.model.weights["rsi"] = 2.0
        self.assertAlmostEqual(
            self.model.predict_proba_up({"rsi": 0.5}),
            1.0 / (1.0 + math.exp(-1.0)),
        )
        self.assertGreater(self.model.predict_proba_up({"rsi": 1000.0}), 0.999999999)
        self.assertLess(self.model.predict_proba_up({"rsi": -1000.0}), 0.000000001)

    def test_full_weight_update_preserves_sgd_formula(self):
        updated = self.model.update({"rsi": 1.0}, True)
        self.assertTrue(updated)
        self.assertAlmostEqual(self.model.weights["rsi"], 0.025)
        self.assertAlmostEqual(self.model.bias, 0.025)
        self.assertEqual(self.model.n_samples, 1.0)

    def test_fractional_sample_weight_scales_gradient_and_sample_count(self):
        self.model.update({"rsi": 1.0}, True, weight=0.25)
        self.assertAlmostEqual(self.model.weights["rsi"], 0.00625)
        self.assertAlmostEqual(self.model.bias, 0.00625)
        self.assertEqual(self.model.n_samples, 0.25)

    def test_learning_rate_decays_with_effective_sample_count(self):
        self.model.n_samples = 50
        self.model.update({"rsi": 1.0}, True)
        self.assertAlmostEqual(self.model.weights["rsi"], 0.0125)
        self.assertAlmostEqual(self.model.n_samples, 51.0)

    def test_update_id_is_deduplicated_and_persisted_across_reload(self):
        self.assertTrue(self.model.update({"rsi": 1.0}, True, update_id="s-1"))
        before = (dict(self.model.weights), self.model.bias, self.model.n_samples)
        restored = FeatureWeights(
            self.path, self.logger, 3, math.exp, math.isfinite
        )
        self.assertFalse(restored.update({"rsi": 1.0}, True, update_id="s-1"))
        self.assertEqual(
            (restored.weights, restored.bias, restored.n_samples), before
        )

    def test_schema_mismatch_resets_legacy_model(self):
        Path(self.path).write_text(json.dumps({
            "schema_version": 1, "weights": {"rsi": 0.9},
            "bias": 0.2, "n_samples": 120,
        }))
        restored = FeatureWeights(
            self.path, self.logger, 3, math.exp, math.isfinite
        )
        self.assertEqual(restored.n_samples, 0)
        self.assertEqual(restored.bias, 0.0)
        self.assertEqual(set(restored.weights), set(FeatureWeights.FEATURE_NAMES))
        self.assertTrue(self.logger.infos)

    def test_invalid_training_label_raises_type_error(self):
        with self.assertRaises(TypeError):
            self.model.update({"rsi": 0.2}, 1)

    def test_invalid_weight_values_raise_value_error(self):
        for weight in (True, 0, -0.1, 1.01, float("nan"), float("inf")):
            with self.subTest(weight=weight):
                with self.assertRaises(ValueError):
                    self.model.update({"rsi": 0.2}, True, weight=weight)

    def test_invalid_feature_values_raise_value_error(self):
        for features in (
            {"rsi": True},
            {"rsi": float("nan")},
            {"rsi": float("inf")},
            {"rsi": "0.2"},
            [],
        ):
            with self.subTest(features=features):
                with self.assertRaises(ValueError):
                    self.model.update(features, True)


if __name__ == "__main__":
    unittest.main()
