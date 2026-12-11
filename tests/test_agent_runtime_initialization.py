import unittest

from agent_runtime import initialize_agent_runtime


class FakeTracker:
    def __init__(self, dirty):
        self.dirty = dirty
        self.save_count = 0

    def save(self):
        self.save_count += 1


class FakeSignalManager:
    def __init__(self):
        self.evaluated_with = None

    def evaluate_open_signals(self, *models):
        self.evaluated_with = models


class FakeModel:
    def __init__(self, path):
        self.path = path


class AgentRuntimeInitializationTests(unittest.TestCase):
    def make_factories(self):
        return {
            "timeframe_weights": FakeModel,
            "feature_weights": FakeModel,
            "adaptive_threshold": FakeModel,
            "performance_stats": FakeModel,
            "circuit_breaker": FakeModel,
        }

    def test_initializes_models_and_monitors_open_signals_with_same_instances(self):
        paths = {
            "timeframe_weights": "shadow/timeframe.json",
            "feature_weights": "shadow/features.json",
            "adaptive_threshold": "shadow/thresholds.json",
            "performance_stats": "shadow/performance.json",
            "circuit_breaker": "shadow/circuit.json",
        }
        tracker = FakeTracker(dirty=True)
        manager = FakeSignalManager()
        near_miss_calls = []

        context = initialize_agent_runtime(
            state_paths=paths,
            model_factories=self.make_factories(),
            near_miss_tracker_factory=lambda: tracker,
            signal_manager_factory=lambda: manager,
            should_update_weights=lambda: True,
            evaluate_near_misses=lambda weights, current_tracker: near_miss_calls.append(
                (weights, current_tracker)
            ),
        )

        self.assertEqual(tracker.save_count, 1)
        self.assertEqual(context.near_miss_tracker, tracker)
        self.assertEqual(context.signal_manager, manager)
        self.assertEqual(context.timeframe_weights.path, paths["timeframe_weights"])
        self.assertEqual(context.feature_weights.path, paths["feature_weights"])
        self.assertEqual(context.adaptive_threshold.path, paths["adaptive_threshold"])
        self.assertEqual(context.performance_stats.path, paths["performance_stats"])
        self.assertEqual(context.circuit_breaker.path, paths["circuit_breaker"])
        self.assertEqual(
            manager.evaluated_with,
            (
                context.timeframe_weights,
                context.feature_weights,
                context.adaptive_threshold,
                context.performance_stats,
                context.circuit_breaker,
            ),
        )
        self.assertEqual(near_miss_calls, [(context.feature_weights, tracker)])

    def test_skips_tracker_save_and_near_miss_evaluation_when_not_due(self):
        tracker = FakeTracker(dirty=False)
        manager = FakeSignalManager()
        near_miss_calls = []
        paths = {
            "timeframe_weights": "prod/timeframe.json",
            "feature_weights": "prod/features.json",
            "adaptive_threshold": "prod/thresholds.json",
            "performance_stats": "prod/performance.json",
            "circuit_breaker": "prod/circuit.json",
        }

        context = initialize_agent_runtime(
            state_paths=paths,
            model_factories=self.make_factories(),
            near_miss_tracker_factory=lambda: tracker,
            signal_manager_factory=lambda: manager,
            should_update_weights=lambda: False,
            evaluate_near_misses=lambda *args: near_miss_calls.append(args),
        )

        self.assertEqual(tracker.save_count, 0)
        self.assertEqual(near_miss_calls, [])
        self.assertIs(manager.evaluated_with[1], context.feature_weights)


if __name__ == "__main__":
    unittest.main()
