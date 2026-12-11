import pathlib
import re
import unittest


class AgentWorkflowScheduleTests(unittest.TestCase):
    def test_schedule_uses_quarter_hour_cadence_away_from_hour_boundary(self):
        workflow = pathlib.Path(".github/workflows/agent.yml").read_text(encoding="utf-8")
        match = re.search(r"^\s*- cron:\s*['\"]([^'\"]+)['\"]", workflow, re.MULTILINE)
        self.assertIsNotNone(match, "agent workflow must define a schedule")
        self.assertEqual(match.group(1), "7,22,37,52 * * * *")

    def test_manual_dispatch_remains_available(self):
        workflow = pathlib.Path(".github/workflows/agent.yml").read_text(encoding="utf-8")
        self.assertRegex(workflow, r"(?m)^\s{2}workflow_dispatch:\s*$")


if __name__ == "__main__":
    unittest.main()
