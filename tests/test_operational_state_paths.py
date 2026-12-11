import unittest
from pathlib import Path

import agent
import data_sources


class OperationalStatePathsTests(unittest.TestCase):
    def test_operational_logs_caches_and_scheduler_state_use_managed_state(self):
        names = (
            "SHADOW_LOG_FILE",
            "LOG_MAINTENANCE_STATE_FILE",
            "HEARTBEAT_STATE_FILE",
            "PRICE_REQUEST_CACHE_FILE",
            "DATA_FETCH_ERRORS_FILE",
            "NEAR_MISS_LOG_FILE",
            "NEAR_MISS_PENDING_FILE",
            "SHADOW_NEAR_MISS_LOG_FILE",
            "SHADOW_NEAR_MISS_PENDING_FILE",
            "MACRO_DATA_FILE",
            "MACRO_STATE_FILE",
            "DAILY_SCORES_CACHE_FILE",
            "SHADOW_DAILY_SCORES_CACHE_FILE",
            "CHART_AI_STATE_FILE",
            "MARKET_ANALYSIS_HISTORY_FILE",
            "VISION_FORECASTS_FILE",
            "MORNING_REPORT_STATE_FILE",
            "MARKET_SCHEDULE_STATE_FILE",
        )
        expected_root = Path(agent.__file__).resolve().parent / "state"
        for name in names:
            with self.subTest(name=name):
                actual = Path(getattr(agent, name))
                self.assertEqual(actual, expected_root / actual.name)

    def test_data_source_error_log_shares_canonical_state_file(self):
        expected = Path(agent.__file__).resolve().parent / "state" / "data_fetch_errors.jsonl"
        self.assertEqual(Path(agent.DATA_FETCH_ERRORS_FILE), expected)
        self.assertEqual(Path(data_sources.ERROR_LOG_FILE), expected)

    def test_workflow_archives_canonical_state_without_legacy_root_duplicates(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "agent.yml").read_text(encoding="utf-8")
        self.assertIn("state reports", workflow)
        self.assertIn("shadow_strategy_ledger", workflow)
        self.assertNotIn("signals_history.json", workflow)
        self.assertNotIn("log_maintenance_state.json", workflow)



if __name__ == "__main__":
    unittest.main()
