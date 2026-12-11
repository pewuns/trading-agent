import json
import tempfile
import unittest
from pathlib import Path

from state_paths import state_path


class JsonStateCollisionTests(unittest.TestCase):
    def _create_collision(self, root, legacy_data, canonical_data, name="signals_history.json"):
        legacy = root / name
        canonical = root / "state" / name
        canonical.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(json.dumps(legacy_data), encoding="utf-8")
        canonical.write_text(json.dumps(canonical_data), encoding="utf-8")
        return legacy, canonical

    def test_merges_non_conflicting_signal_keys_and_removes_legacy_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(
                root, {"old": {"score": 1}, "shared": {"score": 2}},
                {"shared": {"score": 2}, "new": {"score": 3}},
            )

            resolved = state_path("signals_history.json", root=root)

            self.assertEqual(json.loads(resolved.read_text(encoding="utf-8")), {
                "old": {"score": 1}, "shared": {"score": 2}, "new": {"score": 3}
            })
            self.assertFalse(legacy.exists())
            self.assertTrue(canonical.exists())

    def test_conflicting_signal_key_aborts_without_changing_either_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy_data = {"same": {"score": 1}, "legacy": True}
            canonical_data = {"same": {"score": 9}, "canonical": True}
            legacy, canonical = self._create_collision(root, legacy_data, canonical_data)
            legacy_before = legacy.read_bytes()
            canonical_before = canonical.read_bytes()

            with self.assertRaisesRegex(ValueError, "conflicting JSON object keys"):
                state_path("signals_history.json", root=root)

            self.assertEqual(legacy.read_bytes(), legacy_before)
            self.assertEqual(canonical.read_bytes(), canonical_before)

    def test_invalid_json_aborts_without_changing_either_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(root, {"old": 1}, {"new": 2})
            canonical.write_text("{invalid", encoding="utf-8")
            legacy_before, canonical_before = legacy.read_bytes(), canonical.read_bytes()

            with self.assertRaises(json.JSONDecodeError):
                state_path("signals_history.json", root=root)

            self.assertEqual(legacy.read_bytes(), legacy_before)
            self.assertEqual(canonical.read_bytes(), canonical_before)

    def test_non_object_json_aborts_without_changing_either_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(root, [1, 2], {"new": 2})
            legacy_before, canonical_before = legacy.read_bytes(), canonical.read_bytes()

            with self.assertRaisesRegex(ValueError, "both JSON state files must contain objects"):
                state_path("signals_history.json", root=root)

            self.assertEqual(legacy.read_bytes(), legacy_before)
            self.assertEqual(canonical.read_bytes(), canonical_before)

    def test_merges_ai_memory_lessons_and_deduplicates_shared_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shared = {"timestamp": "2026-12-10T12:00:00+00:00", "lesson": "shared"}
            legacy, canonical = self._create_collision(
                root,
                {"lessons": [
                    {"timestamp": "2026-12-10T11:00:00+00:00", "lesson": "legacy"},
                    shared,
                ]},
                {"lessons": [
                    shared,
                    {"timestamp": "2026-12-10T13:00:00+00:00", "lesson": "canonical"},
                ]},
                name="ai_memory.json",
            )

            resolved = state_path("ai_memory.json", root=root)

            self.assertEqual(json.loads(resolved.read_text(encoding="utf-8")), {
                "lessons": [
                    {"timestamp": "2026-12-10T11:00:00+00:00", "lesson": "legacy"},
                    shared,
                    {"timestamp": "2026-12-10T13:00:00+00:00", "lesson": "canonical"},
                ]
            })
            self.assertFalse(legacy.exists())
            self.assertTrue(canonical.exists())

    def test_invalid_ai_memory_lessons_abort_without_changing_either_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(
                root, {"lessons": {"not": "a list"}}, {"lessons": []},
                name="ai_memory.json",
            )
            legacy_before, canonical_before = legacy.read_bytes(), canonical.read_bytes()

            with self.assertRaisesRegex(ValueError, "lessons must be a list"):
                state_path("ai_memory.json", root=root)

            self.assertEqual(legacy.read_bytes(), legacy_before)
            self.assertEqual(canonical.read_bytes(), canonical_before)


    def test_merges_timeframe_weight_models_and_unions_processed_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(
                root,
                {
                    "schema_version": 2,
                    "weights": {"15m": 0.8, "1h": 0.2},
                    "update_counts": {"15m": 4, "1h": 2},
                    "processed_update_ids": ["a", "b"],
                },
                {
                    "schema_version": 2,
                    "weights": {"15m": 0.4, "1h": 0.6, "4h": 0.5},
                    "update_counts": {"15m": 2, "1h": 4, "4h": 2},
                    "processed_update_ids": ["b", "c"],
                },
                name="timeframe_weights.json",
            )

            resolved = state_path("timeframe_weights.json", root=root)
            payload = json.loads(resolved.read_text(encoding="utf-8"))

            self.assertEqual(payload["schema_version"], 2)
            self.assertEqual(payload["update_counts"], {"15m": 4, "1h": 4, "4h": 2})
            self.assertEqual(payload["processed_update_ids"], ["a", "b", "c"])
            self.assertAlmostEqual(sum(payload["weights"].values()), 1.0)
            self.assertAlmostEqual(payload["weights"]["15m"], (4.0 / 6.0) / (4.0 / 6.0 + 2.8 / 6.0 + 0.5))
            self.assertAlmostEqual(payload["weights"]["1h"], (2.8 / 6.0) / (4.0 / 6.0 + 2.8 / 6.0 + 0.5))
            self.assertAlmostEqual(payload["weights"]["4h"], 0.5 / (4.0 / 6.0 + 2.8 / 6.0 + 0.5))
            self.assertFalse(legacy.exists())

    def test_identical_timeframe_history_does_not_double_count_updates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = {
                "schema_version": 2,
                "weights": {"15m": 0.7, "1h": 0.3},
                "update_counts": {"15m": 5, "1h": 5},
                "processed_update_ids": ["same"],
            }
            self._create_collision(root, state, state, name="timeframe_weights.json")

            payload = json.loads(state_path(
                "timeframe_weights.json", root=root
            ).read_text(encoding="utf-8"))

            self.assertEqual(payload["update_counts"], {"15m": 5, "1h": 5})
            self.assertEqual(payload["processed_update_ids"], ["same"])
            self.assertAlmostEqual(payload["weights"]["15m"], 0.7)

    def test_incompatible_timeframe_schema_aborts_without_changing_copies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(
                root,
                {"schema_version": 1, "weights": {"15m": 1.0}},
                {"schema_version": 2, "weights": {"15m": 1.0}},
                name="timeframe_weights.json",
            )
            before = legacy.read_bytes(), canonical.read_bytes()

            with self.assertRaisesRegex(ValueError, "incompatible timeframe weight schemas"):
                state_path("timeframe_weights.json", root=root)

            self.assertEqual((legacy.read_bytes(), canonical.read_bytes()), before)

    def test_merges_shadow_signal_history_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(
                root, {"shadow-old": {"status": "closed"}},
                {"shadow-new": {"status": "open"}},
                name="shadow_signals_history.json",
            )

            resolved = state_path("shadow_signals_history.json", root=root)

            self.assertEqual(json.loads(resolved.read_text(encoding="utf-8")), {
                "shadow-old": {"status": "closed"},
                "shadow-new": {"status": "open"},
            })
            self.assertFalse(legacy.exists())
            self.assertTrue(canonical.exists())


    def test_merges_legacy_timeframe_payloads_without_schema_as_reset_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy_payload = {
                "weights": {"5m": 0.13, "15m": 0.19},
                "update_counts": {"5m": 1, "15m": 1},
            }
            canonical_payload = {
                "weights": {"5m": 0.13, "15m": 0.19},
                "update_counts": {"5m": 1, "15m": 1},
            }
            legacy, canonical = self._create_collision(
                root, legacy_payload, canonical_payload,
                name="timeframe_weights.json",
            )

            payload = json.loads(state_path(
                "timeframe_weights.json", root=root
            ).read_text(encoding="utf-8"))

            # TimeframeWeights.load() deliberately resets pre-v2 files to
            # configured defaults, so migration must preserve that contract.
            self.assertEqual(payload, {
                "schema_version": 2,
                "weights": {},
                "update_counts": {},
                "processed_update_ids": [],
            })
            self.assertFalse(legacy.exists())
            self.assertTrue(canonical.exists())

    def test_mixed_legacy_and_v2_timeframe_collision_keeps_only_v2_learning(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(
                root,
                {"weights": {"15m": 0.9}, "update_counts": {"15m": 99}},
                {
                    "schema_version": 2,
                    "weights": {"15m": 0.6, "1h": 0.4},
                    "update_counts": {"15m": 3, "1h": 2},
                    "processed_update_ids": ["new"],
                },
                name="timeframe_weights.json",
            )

            payload = json.loads(state_path(
                "timeframe_weights.json", root=root
            ).read_text(encoding="utf-8"))

            self.assertEqual(payload["weights"], {"15m": 0.6, "1h": 0.4})
            self.assertEqual(payload["update_counts"], {"15m": 3, "1h": 2})
            self.assertEqual(payload["processed_update_ids"], ["new"])
            self.assertFalse(legacy.exists())
            self.assertTrue(canonical.exists())

    def test_v2_timeframe_collision_accepts_legacy_missing_processed_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy, canonical = self._create_collision(
                root,
                {
                    "schema_version": 2,
                    "weights": {"15m": 0.6, "1h": 0.4},
                    "update_counts": {"15m": 2, "1h": 1},
                },
                {
                    "schema_version": 2,
                    "weights": {"15m": 0.5, "1h": 0.5},
                    "update_counts": {"15m": 1, "1h": 2},
                    "processed_update_ids": ["new"],
                },
                name="timeframe_weights.json",
            )

            payload = json.loads(state_path(
                "timeframe_weights.json", root=root
            ).read_text(encoding="utf-8"))

            self.assertEqual(payload["processed_update_ids"], ["new"])
            self.assertEqual(payload["update_counts"], {"15m": 3, "1h": 3})
            self.assertFalse(legacy.exists())
            self.assertTrue(canonical.exists())


if __name__ == "__main__":
    unittest.main()
