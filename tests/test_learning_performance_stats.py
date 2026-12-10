import json
import tempfile
import unittest
from pathlib import Path

from learning.performance_stats import PerformanceStats


class PerformanceStatsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp_dir.name) / "performance.json")

        class Logger:
            def __init__(self):
                self.warnings = []
                self.errors = []

            def warning(self, message):
                self.warnings.append(message)

            def error(self, message):
                self.errors.append(message)

        self.logger = Logger()
        self.stats = PerformanceStats(
            self.path, self.logger, default_min_samples=4
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_missing_file_starts_with_empty_records(self):
        self.assertEqual(self.stats.records, [])

    def test_record_persists_market_and_verified_cost_flag(self):
        self.assertTrue(
            self.stats.record(
                "win", 1.5, signal_id="s-1", market="gold",
                costs_verified=True,
            )
        )
        with open(self.path, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload[0]["market"], "GOLD")
        self.assertIs(payload[0]["costs_verified"], True)
        self.assertEqual(payload[0]["signal_id"], "s-1")

    def test_invalid_outcome_is_ignored(self):
        self.assertIsNone(self.stats.record("cancelled", 1.0))
        self.assertEqual(self.stats.records, [])
        self.assertFalse(Path(self.path).exists())

    def test_duplicate_signal_id_is_rejected(self):
        self.assertTrue(self.stats.record("win", 1.0, signal_id="s-2"))
        self.assertFalse(self.stats.record("loss", -1.0, signal_id="s-2"))
        self.assertEqual(len(self.stats.records), 1)

    def test_get_stats_uses_only_cost_verified_settled_records(self):
        for outcome, realized_r in (
            ("win", 2.0),
            ("win", 1.0),
            ("loss", -0.5),
            ("loss", -1.5),
            ("timeout", 10.0),
        ):
            self.stats.record(
                outcome, realized_r, market="GOLD", costs_verified=True
            )
        self.stats.record("win", 99.0, market="GOLD", costs_verified=False)
        self.assertEqual(
            self.stats.get_stats(min_samples=2, market="gold"),
            (0.5, 1.5, 1.0),
        )

    def test_get_stats_requires_minimum_samples_and_both_sides(self):
        self.stats.records = [
            {"outcome": "win", "r_multiple": 1.0, "costs_verified": True},
            {"outcome": "loss", "r_multiple": -1.0, "costs_verified": True},
        ]
        self.assertIsNone(self.stats.get_stats())
        self.stats.records = [
            {"outcome": "win", "r_multiple": 1.0, "costs_verified": True}
            for _ in range(4)
        ]
        self.assertIsNone(self.stats.get_stats())

    def test_market_filter_is_case_insensitive_and_excludes_other_markets(self):
        for outcome, realized_r, market in (
            ("win", 2.0, "GOLD"),
            ("loss", -1.0, "GOLD"),
            ("win", 4.0, "BTC"),
            ("loss", -2.0, "BTC"),
        ):
            self.stats.record(
                outcome, realized_r, market=market, costs_verified=True
            )
        self.assertEqual(
            self.stats.get_stats(min_samples=2, market="gold"),
            (0.5, 2.0, 1.0),
        )
        self.assertEqual(
            self.stats.get_stats(min_samples=2, market="btc"),
            (0.5, 4.0, 2.0),
        )

    def test_load_malformed_json_logs_warning_and_falls_back(self):
        Path(self.path).write_text("{broken")
        restored = PerformanceStats(self.path, self.logger, 4)
        self.assertEqual(restored.records, [])
        self.assertEqual(len(self.logger.warnings), 1)

    def test_save_retains_only_last_1000_records(self):
        self.stats.records = [
            {"outcome": "win", "r_multiple": 1.0, "index": index}
            for index in range(1001)
        ]
        self.stats.save()
        with open(self.path, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(len(payload), 1000)
        self.assertEqual(payload[0]["index"], 1)
        self.assertEqual(payload[-1]["index"], 1000)


if __name__ == "__main__":
    unittest.main()
