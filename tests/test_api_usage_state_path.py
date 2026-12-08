import unittest
from pathlib import Path

import agent


class APIUsageStatePathTests(unittest.TestCase):
    def test_api_usage_telemetry_uses_managed_state_directory(self):
        expected = Path(__file__).resolve().parents[1] / "state" / "api_usage.json"

        self.assertEqual(Path(agent.API_USAGE_FILE), expected)
        self.assertEqual(Path(agent.API_USAGE.path), expected)


if __name__ == "__main__":
    unittest.main()
