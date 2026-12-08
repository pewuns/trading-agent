import unittest

from provider_benchmark import compare_provider_results


class ProviderBenchmarkTests(unittest.TestCase):
    def test_metrics_and_agreement_use_only_matched_signal_ids(self):
        results = [
            {"provider": "mistral", "signal_id": "s1", "status": "ok",
             "decision": "SELECT", "schema_valid": True, "latency_ms": 100,
             "prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
            {"provider": "groq", "signal_id": "s1", "status": "ok",
             "decision": "SELECT", "schema_valid": True, "latency_ms": 80,
             "prompt_tokens": 18, "completion_tokens": 12, "total_tokens": 30},
            {"provider": "mistral", "signal_id": "s2", "status": "ok",
             "decision": "ABSTAIN", "schema_valid": True, "latency_ms": 120,
             "prompt_tokens": 22, "completion_tokens": 8, "total_tokens": 30},
            {"provider": "groq", "signal_id": "s3", "status": "error",
             "error": "quota", "schema_valid": False, "latency_ms": 5},
        ]
        report = compare_provider_results(results)
        self.assertEqual(report["providers"]["mistral"]["successful"], 2)
        self.assertEqual(report["providers"]["mistral"]["total_tokens"], 60)
        self.assertEqual(report["pairwise_agreement"][0]["n_compared"], 1)
        self.assertEqual(report["pairwise_agreement"][0]["agreement_rate"], 1.0)
        self.assertEqual(report["deployment_eligible"], False)
        self.assertIsNone(report["quality_winner"])

    def test_decision_disagreement_is_reported_for_same_signal(self):
        report = compare_provider_results([
            {"provider": "mistral", "signal_id": "s1", "status": "ok",
             "decision": "SELECT", "schema_valid": True},
            {"provider": "groq", "signal_id": "s1", "status": "ok",
             "decision": "REJECT", "schema_valid": True},
        ])
        pair = report["pairwise_agreement"][0]
        self.assertEqual(pair["agreement_rate"], 0.0)
        self.assertEqual(pair["disagreements"][0]["signal_id"], "s1")

    def test_duplicate_provider_signal_pair_is_rejected(self):
        row = {"provider": "mistral", "signal_id": "s1", "status": "ok"}
        with self.assertRaises(ValueError):
            compare_provider_results([row, dict(row)])

    def test_report_does_not_claim_quality_or_deployment_from_unlabeled_fixture(self):
        report = compare_provider_results([])
        self.assertIsNone(report["quality_winner"])
        self.assertFalse(report["deployment_eligible"])
        self.assertEqual(report["cost_mode"], "disabled")


if __name__ == "__main__":
    unittest.main()
