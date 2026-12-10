import unittest

from signals.portfolio import apply_cluster_limits, open_signal_cluster_counts


class SignalClusterLimitTests(unittest.TestCase):
    def setUp(self):
        self.clusters = {
            "BITCOIN": "crypto",
            "ETHEREUM": "crypto",
            "SOLANA": "crypto",
            "DAX": "indices_eu",
        }

    def test_existing_open_positions_count_toward_cluster_limit(self):
        existing = {
            "one": {"name": "BITCOIN", "status": "open"},
            "two": {"name": "ETHEREUM", "status": "closed"},
            "three": {"name": "DAX", "status": "open"},
        }
        self.assertEqual(
            open_signal_cluster_counts(existing, self.clusters),
            {"crypto": 1, "indices_eu": 1},
        )

    def test_candidate_order_is_preserved_and_cluster_cap_applied(self):
        candidates = [
            {"name": "BITCOIN", "confidence": 0.9},
            {"name": "ETHEREUM", "confidence": 0.8},
            {"name": "DAX", "confidence": 0.7},
            {"name": "SOLANA", "confidence": 0.6},
        ]
        accepted = apply_cluster_limits(
            candidates, self.clusters, max_per_cluster=2,
            existing_counts={"crypto": 1},
        )
        self.assertEqual(
            [item["name"] for item in accepted],
            ["BITCOIN", "DAX"],
        )

    def test_unknown_markets_share_other_cluster(self):
        candidates = [{"name": "UNKNOWN_A"}, {"name": "UNKNOWN_B"}]
        accepted = apply_cluster_limits(candidates, self.clusters, max_per_cluster=1)
        self.assertEqual([item["name"] for item in accepted], ["UNKNOWN_A"])

    def test_input_signals_and_existing_counts_are_not_mutated(self):
        candidates = [{"name": "BITCOIN"}]
        existing = {"crypto": 1}
        apply_cluster_limits(candidates, self.clusters, max_per_cluster=2,
                             existing_counts=existing)
        self.assertEqual(existing, {"crypto": 1})
        self.assertEqual(candidates, [{"name": "BITCOIN"}])


if __name__ == "__main__":
    unittest.main()
