import unittest

import agent
from signals.manager import SignalManager as ExtractedSignalManager


class SignalManagerExtractionTests(unittest.TestCase):
    def test_agent_keeps_compatibility_adapter_over_extracted_manager(self):
        self.assertIsInstance(agent.SignalManager, type)
        self.assertIs(agent.SignalManager.__bases__[0], ExtractedSignalManager)

    def test_extracted_manager_is_not_defined_in_agent_module(self):
        self.assertEqual(ExtractedSignalManager.__module__, "signals.manager")


if __name__ == "__main__":
    unittest.main()

