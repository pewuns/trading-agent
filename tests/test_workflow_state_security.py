import unittest
from pathlib import Path


class WorkflowStateSecurityTests(unittest.TestCase):
    def test_workflow_does_not_commit_or_publish_plaintext_runtime_state(self):
        workflow = Path(".github/workflows/agent.yml").read_text(encoding="utf-8")
        self.assertNotIn("git add -A", workflow)
        self.assertNotIn("git push", workflow)
        self.assertNotIn("actions/upload-artifact", workflow)
        self.assertIn("actions/cache/restore@v4", workflow)
        self.assertIn("actions/cache/save@v4", workflow)
        self.assertIn("openssl enc -d -aes-256-cbc -pbkdf2", workflow)
        self.assertIn("openssl enc -aes-256-cbc -pbkdf2", workflow)
        self.assertIn("hmac.new", workflow)
        self.assertIn("hashlib.sha256", workflow)
        self.assertIn("set -euo pipefail", workflow)
        self.assertNotIn("openssl dgst -sha256 -mac HMAC", workflow)
        self.assertIn("secrets.STATE_ENCRYPTION_KEY", workflow)
        self.assertIn("trading-agent-state-v2-", workflow)
        self.assertIn("research_experiments strategy_archive shadow_strategy_ledger", workflow)
        self.assertIn("state reports", workflow)
        self.assertNotIn("SEALED_HOLDOUT_KEY", workflow)
        self.assertNotIn("sealed_holdout_vault", workflow)
        ignore = Path(".gitignore").read_text(encoding="utf-8")
        self.assertIn("/research_experiments/", ignore)
        self.assertIn("/strategy_archive/", ignore)
        self.assertIn("/shadow_strategy_ledger/", ignore)
        self.assertIn("/sealed_holdout_vault/", ignore)

    def test_failed_agent_run_does_not_encrypt_or_save_partial_runtime_state(self):
        workflow = Path(".github/workflows/agent.yml").read_text(encoding="utf-8")
        self.assertIn("id: run-agent", workflow)
        self.assertIn("if: success() && steps.run-agent.outcome == 'success'", workflow)
        self.assertEqual(
            workflow.count("if: success() && steps.run-agent.outcome == 'success'"), 2
        )

    def test_workflow_persists_all_managed_state_in_canonical_directories_only(self):
        import re
        import subprocess

        workflow = Path(".github/workflows/agent.yml").read_text(encoding="utf-8")
        tracked_sources = subprocess.check_output(
            ["git", "ls-files", "*.py"], text=True
        ).splitlines()
        managed_names = set()
        for source_name in tracked_sources:
            if source_name.startswith("tests/"):
                continue
            source = Path(source_name).read_text(encoding="utf-8")
            managed_names.update(
                re.findall(r"(?:state_path|report_path)\('([^']+)'", source)
            )
        archive_section = workflow.split("tar -czf .runtime-state.tar.gz", 1)[1].split(
            "rm -f .runtime-state.enc", 1
        )[0]
        self.assertIn("state reports", archive_section)
        for name in sorted(managed_names):
            if "/" in name:
                continue
            with self.subTest(state_file=name):
                self.assertNotRegex(
                    archive_section,
                    rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])",
                )


if __name__ == "__main__":
    unittest.main()
