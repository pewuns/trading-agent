import tempfile
import unittest
from pathlib import Path

from state_paths import state_path, report_path


class StatePathTests(unittest.TestCase):
    def test_state_path_migrates_existing_legacy_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "shadow_trades.jsonl"
            legacy.write_text('{"event":"old"}\n', encoding="utf-8")

            resolved = state_path("shadow_trades.jsonl", root=root)

            self.assertEqual(resolved, root / "state" / "shadow_trades.jsonl")
            self.assertEqual(resolved.read_text(encoding="utf-8"), '{"event":"old"}\n')
            self.assertFalse(legacy.exists())

    def test_state_path_migrates_existing_legacy_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "shadow_strategy_ledger"
            legacy.mkdir()
            (legacy / "DAX_1h.jsonl").write_text('{"event_id":"x"}\n', encoding="utf-8")

            resolved = state_path("shadow_strategy_ledger", root=root)

            self.assertTrue((resolved / "DAX_1h.jsonl").is_file())
            self.assertFalse(legacy.exists())

    def test_state_path_refuses_to_overwrite_when_both_locations_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "api_usage.json"
            legacy.write_text("legacy", encoding="utf-8")
            canonical = root / "state" / "api_usage.json"
            canonical.parent.mkdir()
            canonical.write_text("canonical", encoding="utf-8")

            resolved = state_path("api_usage.json", root=root)

            self.assertEqual(resolved.read_text(encoding="utf-8"), "canonical")
            quarantined = list((root / "state" / "_legacy_conflicts").glob("api_usage.json.*"))
            self.assertEqual(len(quarantined), 1)
            self.assertEqual(quarantined[0].read_text(encoding="utf-8"), "legacy")
            self.assertFalse(legacy.exists())

    def test_report_path_migrates_legacy_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "backtest_results.json"
            legacy.write_text('[{"market":"DAX"}]', encoding="utf-8")

            resolved = report_path("backtest_results.json", root=root)

            self.assertEqual(resolved, root / "reports" / "backtest_results.json")
            self.assertEqual(resolved.read_text(encoding="utf-8"), '[{"market":"DAX"}]')
            self.assertFalse(legacy.exists())

    def test_state_path_preserves_nested_relative_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resolved = state_path("shadow_strategy_ledger/DAX_1h.jsonl", root=root)
            self.assertEqual(
                resolved, root / "state" / "shadow_strategy_ledger" / "DAX_1h.jsonl"
            )

    def test_state_path_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                state_path("../secrets.txt", root=Path(directory))

    def test_report_path_uses_reports_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = report_path("backtest_results.json", root=root)
            self.assertEqual(result, root / "reports" / "backtest_results.json")


    def test_state_path_merges_jsonl_collision_without_losing_unique_records(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "shadow_trades.jsonl"
            legacy.write_text(
                '{"id":"old"}\n{"id":"shared"}\n',
                encoding="utf-8",
            )
            canonical = root / "state" / "shadow_trades.jsonl"
            canonical.parent.mkdir()
            canonical.write_text(
                '{"id":"shared"}\n{"id":"new"}\n',
                encoding="utf-8",
            )

            resolved = state_path("shadow_trades.jsonl", root=root)

            self.assertEqual(
                resolved.read_text(encoding="utf-8"),
                '{"id":"old"}\n{"id":"shared"}\n{"id":"new"}\n',
            )
            self.assertFalse(legacy.exists())

    def test_state_path_preserves_non_jsonl_collision_safety(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "state.json"
            legacy.write_text('{"legacy":true}', encoding="utf-8")
            canonical = root / "state" / "state.json"
            canonical.parent.mkdir()
            canonical.write_text('{"canonical":true}', encoding="utf-8")

            resolved = state_path("state.json", root=root)

            self.assertEqual(resolved.read_text(encoding="utf-8"), '{"canonical":true}')
            quarantined = list((root / "state" / "_legacy_conflicts").glob("state.json.*"))
            self.assertEqual(len(quarantined), 1)
            self.assertEqual(quarantined[0].read_text(encoding="utf-8"), '{"legacy":true}')
            self.assertFalse(legacy.exists())


    def test_identical_unrecognized_state_files_collapse_without_data_loss(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "api_usage.json"
            legacy.write_text('{"requests": 3}\\n', encoding="utf-8")
            canonical = root / "state" / "api_usage.json"
            canonical.parent.mkdir()
            canonical.write_bytes(legacy.read_bytes())

            resolved = state_path("api_usage.json", root=root)

            self.assertEqual(resolved.read_bytes(), b'{"requests": 3}\\n')
            self.assertFalse(legacy.exists())
            self.assertTrue(canonical.exists())


if __name__ == "__main__":
    unittest.main()
