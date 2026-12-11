import json
import tempfile
import unittest
from pathlib import Path

from state_paths import state_path


class JsonStateCollisionTests(unittest.TestCase):
    def _create_collision(self, root, legacy_data, canonical_data):
        legacy = root / "signals_history.json"
        canonical = root / "state" / "signals_history.json"
        canonical.parent.mkdir(parents=True)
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


if __name__ == "__main__":
    unittest.main()
