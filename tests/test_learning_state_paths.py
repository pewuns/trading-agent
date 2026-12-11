import unittest
from pathlib import Path

import agent


class LearningStatePathsTests(unittest.TestCase):
    def test_learning_and_signal_ledgers_use_managed_state_directory(self):
        names = (
            "SIGNALS_FILE",
            "SIGNAL_ARCHIVE_FILE",
            "AI_MEMORY_FILE",
            "TIMEFRAME_WEIGHTS_FILE",
            "FEATURE_WEIGHTS_FILE",
            "FEATURE_STORE_FILE",
            "ADAPTIVE_THRESHOLD_FILE",
            "PERFORMANCE_STATS_FILE",
            "CIRCUIT_BREAKER_FILE",
            "SHADOW_TIMEFRAME_WEIGHTS_FILE",
            "SHADOW_FEATURE_WEIGHTS_FILE",
            "SHADOW_ADAPTIVE_THRESHOLD_FILE",
            "SHADOW_PERFORMANCE_STATS_FILE",
            "SHADOW_CIRCUIT_BREAKER_FILE",
            "SHADOW_SIGNALS_FILE",
            "SHADOW_SIGNAL_ARCHIVE_FILE",
            "SHADOW_AI_MEMORY_FILE",
            "SHADOW_FEATURE_STORE_FILE",
            "LEARNING_EVENTS_FILE",
            "SHADOW_LEARNING_EVENTS_FILE",
        )
        expected_root = Path(agent.__file__).resolve().parent / "state"
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(Path(getattr(agent, name)), expected_root / Path(getattr(agent, name)).name)

    def test_workflow_archives_canonical_state_without_legacy_root_duplicates(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "agent.yml").read_text(encoding="utf-8")
        self.assertIn("state reports", workflow)
        self.assertIn("shadow_strategy_ledger", workflow)
        self.assertNotIn("signals_history.json", workflow)
        self.assertNotIn("log_maintenance_state.json", workflow)



if __name__ == "__main__":
    unittest.main()
