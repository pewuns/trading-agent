import unittest
from pathlib import Path

from scripts.run_m15_strategy_selector import DEFAULT_OUTPUT_DIR as M15_REPORT_DIR
from scripts.run_multi_strategy_walk_forward import (
    DEFAULT_OUTPUT_DIR as MULTI_STRATEGY_REPORT_DIR,
)


class WalkForwardReportLayoutTests(unittest.TestCase):
    def test_committed_walk_forward_reports_have_one_root_directory(self):
        repository_root = Path(__file__).resolve().parents[1]
        report_root = repository_root / "walk_forward_reports"

        self.assertTrue(report_root.is_dir())
        duplicate_roots = sorted(
            path.name
            for path in repository_root.glob("walk_forward_reports_*")
            if path.is_dir()
        )
        self.assertEqual(duplicate_roots, [])

        for subdirectory in (
            "mtf",
            "dukascopy_20261204",
            "dukascopy_extended_test_20261204",
            "m15_selector_20261206",
            "m15_selector_robustness_20261206",
            "multi_strategy_20261206",
            "multi_strategy_robustness_20261206",
            "old_vs_new_entry_20261206",
            "portfolio_20261206",
            "sr_20261203",
            "sr_rerun_20261203",
        ):
            self.assertTrue((report_root / subdirectory).is_dir(), subdirectory)

    def test_walk_forward_cli_defaults_write_under_canonical_root(self):
        self.assertEqual(
            MULTI_STRATEGY_REPORT_DIR, "walk_forward_reports/multi_strategy"
        )
        self.assertEqual(
            M15_REPORT_DIR, "walk_forward_reports/m15_selector"
        )


if __name__ == "__main__":
    unittest.main()
