import unittest
from types import SimpleNamespace

from signals.learning_updates import apply_learning_updates


class LearningUpdateIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.ledger = SimpleNamespace(
            record=lambda event, key, payload: self.events.append((event, key, payload))
        )
        self.signal = {
            "features": {"rsi": 0.7},
            "costs_verified": True,
            "r_multiple": 0.6,
            "confidence": 0.8,
            "gross_r_multiple": 0.7,\n            "closed_at": "2026-12-10T00:00:00+00:00",
        }
        self.timeframe_calls = []
        self.feature_calls = []
        self.threshold_calls = []
        self.stats_calls = []
        self.tf = SimpleNamespace(
            processed_update_ids=set(),
            update_from_outcome=lambda signal, outcome: (
                self.timeframe_calls.append((signal, outcome)),
                self.tf.processed_update_ids.add("signal-1"),
            ),
        )
        self.features = SimpleNamespace(
            n_samples=12,
            update=lambda *args, **kwargs: self.feature_calls.append((args, kwargs)) or True,
        )
        self.threshold = SimpleNamespace(
            record_outcome=lambda *args, **kwargs: self.threshold_calls.append((args, kwargs))
        )
        self.stats = SimpleNamespace(
            record=lambda *args, **kwargs: self.stats_calls.append((args, kwargs))
        )

    def apply_updates(self, **overrides):
        args = {
            "ledger": self.ledger,
            "signal_id": "signal-1",
            "signal": self.signal,
            "market": "BITCOIN",
            "direction": "LONG",
            "outcome": "win",
            "exit_price": 101.0,
            "timeframe_weights": self.tf,
            "feature_weights": self.features,
            "adaptive_threshold": self.threshold,
            "performance_stats": self.stats,
            "should_update_weights": lambda: True,
            "should_update_threshold": lambda: True,
            "should_record_stats": lambda: True,
        }
        args.update(overrides)
        return apply_learning_updates(**args)

    def test_records_resolved_event_and_only_records_model_updates_after_success(self):
        self.apply_updates()
        self.assertEqual(self.events[0], (
            "outcome_resolved", "signal-1", {
                "signal_id": "signal-1", "market": "BITCOIN", "direction": "LONG",
                "outcome": "win", "gross_r": 0.7, "net_r": None,
                "exit_price": 101.0, "exit_at": "2026-12-10T00:00:00+00:00", "features": {"rsi": 0.7},
                "timeframe_trends": {},
            }
        ))
        self.assertEqual(self.events[1][0:2], ("model_update", "signal-1:timeframe"))
        self.assertEqual(self.events[2][0:2], ("model_update", "signal-1:feature"))
        self.assertEqual(len(self.timeframe_calls), 1)
        self.assertEqual(len(self.feature_calls), 1)
        self.assertEqual(len(self.threshold_calls), 1)
        self.assertEqual(len(self.stats_calls), 1)

    def test_unverified_costs_record_outcome_but_do_not_update_any_model_or_stats(self):
        self.signal["costs_verified"] = False
        self.apply_updates()
        self.assertEqual([event[0] for event in self.events], ["outcome_resolved"])
        self.assertEqual(self.timeframe_calls, [])
        self.assertEqual(self.feature_calls, [])
        self.assertEqual(self.threshold_calls, [])
        self.assertEqual(self.stats_calls, [])

    def test_update_gates_are_respected_independently(self):
        self.apply_updates(
            should_update_weights=lambda: False,
            should_update_threshold=lambda: False,
            should_record_stats=lambda: False,
        )
        self.assertEqual([event[0] for event in self.events], ["outcome_resolved"])
        self.assertEqual(self.timeframe_calls, [])
        self.assertEqual(self.feature_calls, [])
        self.assertEqual(self.threshold_calls, [])
        self.assertEqual(self.stats_calls, [])

    def test_feature_learning_ignores_neutral_outcome_but_other_eligible_updates_continue(self):
        self.signal["r_multiple"] = 0.05
        self.apply_updates()
        self.assertEqual(len(self.timeframe_calls), 1)
        self.assertEqual(self.feature_calls, [])
        self.assertEqual(len(self.threshold_calls), 1)
        self.assertEqual(len(self.stats_calls), 1)
        self.assertFalse(any(event[1] == "signal-1:feature" for event in self.events))

    def test_feature_ledger_event_keeps_sample_weight_and_target_fields(self):
        self.apply_updates()
        feature_event = next(event for event in self.events if event[1] == "signal-1:feature")
        self.assertEqual(feature_event[2], {
            "signal_id": "signal-1", "model": "FeatureWeights",
            "model_samples": 12, "net_r": 0.6, "sample_weight": 0.6,
            "target_went_up": True,
        })


if __name__ == "__main__":
    unittest.main()
