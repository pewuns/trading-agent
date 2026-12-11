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
        self.assertIn("research_experiments strategy_archive", workflow)
        self.assertIn("shadow_strategy_ledger", workflow)
        self.assertIn("shadow_strategy_ledger state", workflow)
        for runtime_path in ("shadow_trades.jsonl", "live_trades.jsonl", "data_fetch_errors_summary.jsonl"):
            self.assertIn(runtime_path, workflow)
        self.assertIn("hexdigest())\' > .runtime-state.mac", workflow)
        self.assertNotIn("XTB_LOGIN", workflow)
        self.assertNotIn("XTB_PASSWORD", workflow)
        ignore = Path(".gitignore").read_text(encoding="utf-8")
        self.assertIn("/research_experiments/", ignore)
        self.assertIn("/strategy_archive/", ignore)
        self.assertIn("/shadow_strategy_ledger/", ignore)
        self.assertIn("/sealed_holdout_vault/", ignore)
        self.assertNotIn("SEALED_HOLDOUT_KEY", workflow)
        self.assertNotIn("sealed_holdout_vault", workflow)


    def test_failed_agent_run_does_not_encrypt_or_save_partial_runtime_state(self):
        workflow = Path(".github/workflows/agent.yml").read_text(encoding="utf-8")
        self.assertIn("id: run-agent", workflow)
        self.assertIn(
            "if: success() && steps.run-agent.outcome == 'success'",
            workflow,
        )
        self.assertEqual(
            workflow.count("if: success() && steps.run-agent.outcome == 'success'"),
            2,
        )


    def test_workflow_persists_canonical_state_without_archiving_legacy_roots(self):
        import re

        workflow = Path(".github/workflows/agent.yml").read_text(encoding="utf-8")
        managed_names = set()
        for source_path in Path(".").rglob("*.py"):
            if "tests" in source_path.parts:
                continue
            source = source_path.read_text(encoding="utf-8")
            managed_names.update(
                re.findall(r"state_path\\(['\\\"]([^'\\\"]+)", source)
            )
        archive_section = workflow.split("tar -czf .runtime-state.tar.gz", 1)[1].split(
            "rm -f .runtime-state.enc", 1
        )[0]
        self.assertIn("state", archive_section)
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
