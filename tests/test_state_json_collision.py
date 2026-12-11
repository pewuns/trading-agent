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


if __name__ == "__main__":
    unittest.main()
