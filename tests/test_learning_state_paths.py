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

    def test_workflow_archives_canonical_state_and_keeps_legacy_paths_for_migration(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "agent.yml").read_text(encoding="utf-8")
        self.assertIn("shadow_strategy_ledger state", workflow)
        for legacy_name in (
            "signals_history.json",
            "signal_archive.jsonl",
            "ai_memory.json",
            "timeframe_weights.json",
            "feature_weights.json",
            "feature_store.jsonl",
            "adaptive_thresholds.json",
            "performance_stats.json",
            "circuit_breaker_state.json",
            "shadow_timeframe_weights.json",
            "shadow_feature_weights.json",
            "shadow_adaptive_thresholds.json",
            "shadow_performance_stats.json",
            "shadow_circuit_breaker_state.json",
            "shadow_signals_history.json",
            "shadow_signal_archive.jsonl",
            "shadow_ai_memory.json",
            "shadow_feature_store.jsonl",
            "learning_events.jsonl",
            "shadow_learning_events.jsonl",
        ):
            with self.subTest(legacy_name=legacy_name):
                self.assertIn(legacy_name, workflow)


if __name__ == "__main__":
    unittest.main()
