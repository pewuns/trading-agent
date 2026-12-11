import inspect
import unittest
from unittest.mock import patch

import agent
from signals.manager import SignalManager as ExtractedSignalManager


class SignalManagerExtractionTests(unittest.TestCase):
    def test_agent_keeps_compatibility_adapter_over_extracted_manager(self):
        self.assertIsInstance(agent.SignalManager, type)
        self.assertIs(agent.SignalManager.__bases__[0], ExtractedSignalManager)

    def test_extracted_manager_is_not_defined_in_agent_module(self):
        self.assertEqual(ExtractedSignalManager.__module__, "signals.manager")

    def test_agent_adapter_preserves_timeout_default(self):
        parameter = inspect.signature(agent.SignalManager.evaluate_open_signals).parameters["max_age_hours"]
        self.assertEqual(parameter.default, agent.SIGNAL_TIMEOUT_HOURS)

    def test_agent_runtime_dependencies_remain_dynamic_after_construction(self):
        manager = agent.SignalManager(file_path=":memory:", archive_path=":memory:")
        replacement = object()
        with patch.object(agent, "get_price_data", replacement):
            self.assertIs(manager.runtime.get_price_data, replacement)


if __name__ == "__main__":
    unittest.main()

