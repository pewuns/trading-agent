import unittest

from strategies.current import CurrentStrategy
from strategies.registry import StrategyRegistry
from strategies.trend_pullback import TrendPullbackStrategy
import agent


def current_factory():
    return CurrentStrategy(
        entry_validator=lambda *args: True,
        spread_filter=lambda *args: True,
    )


class StrategyRegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = StrategyRegistry(
            strategy_factories={
                "current_mtf_v1": current_factory,
                "trend_pullback_v1": TrendPullbackStrategy,
            },
            assignments={
                "DAX": "current_mtf_v1",
                "EUR/USD": "current_mtf_v1",
                "GOLD": "current_mtf_v1",
            },
        )

    def test_resolves_strategy_by_instrument_assignment(self):
        self.assertIsInstance(self.registry.resolve("DAX"), CurrentStrategy)
        self.assertEqual(self.registry.strategy_id_for("GOLD"), "current_mtf_v1")

    def test_strategy_instances_are_isolated_per_instrument(self):
        dax = self.registry.resolve("DAX")
        eurusd = self.registry.resolve("EUR/USD")
        self.assertIsNot(dax, eurusd)
        self.assertIs(dax, self.registry.resolve("DAX"))

    def test_reassignment_changes_only_the_selected_instrument(self):
        revised = self.registry.with_assignment("DAX", "trend_pullback_v1")
        self.assertIsInstance(revised.resolve("DAX"), TrendPullbackStrategy)
        self.assertEqual(revised.strategy_id_for("EUR/USD"), "current_mtf_v1")
        self.assertEqual(self.registry.strategy_id_for("DAX"), "current_mtf_v1")

    def test_unknown_instrument_is_not_silently_assigned_a_default(self):
        with self.assertRaisesRegex(KeyError, "UNKNOWN"):
            self.registry.resolve("UNKNOWN")

    def test_unknown_strategy_cannot_be_assigned(self):
        with self.assertRaisesRegex(ValueError, "unknown strategy"):
            self.registry.with_assignment("DAX", "missing_strategy")



class LiveInstrumentAssignmentTests(unittest.TestCase):
    def test_every_configured_live_instrument_remains_on_current_mtf_strategy(self):
        self.assertEqual(set(agent.STRATEGY_ASSIGNMENTS), set(agent.MARKETS))
        self.assertTrue(all(
            strategy_id == "current_mtf_v1"
            for strategy_id in agent.STRATEGY_ASSIGNMENTS.values()
        ))
        self.assertTrue(all(
            agent.STRATEGY_REGISTRY.strategy_id_for(name) == "current_mtf_v1"
            for name in agent.MARKETS
        ))

    def test_live_strategy_instances_are_independent_per_instrument(self):
        self.assertIsNot(
            agent.STRATEGY_REGISTRY.resolve("DAX"),
            agent.STRATEGY_REGISTRY.resolve("EUR/USD"),
        )

if __name__ == "__main__":
    unittest.main()
