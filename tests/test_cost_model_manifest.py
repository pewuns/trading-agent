import ast
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def market_catalog():
    tree = ast.parse((ROOT / "agent.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "MARKETS"
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("MARKETS catalog not found")


class CostModelManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(
            (ROOT / "risk" / "cost_model_v1.json").read_text(encoding="utf-8")
        )

    def test_manifest_covers_every_supported_market_and_matches_data_symbols(self):
        markets = market_catalog()
        self.assertEqual(set(self.manifest["instruments"]), set(markets))
        for name, market in markets.items():
            with self.subTest(instrument=name):
                record = self.manifest["instruments"][name]
                self.assertEqual(record["market_data_symbol"], market["symbol"])
                self.assertEqual(record["market_type"], market["type"])

    def test_unverified_costs_are_explicitly_blocked_and_never_defaulted(self):
        required = (
            "execution_venue",
            "execution_symbol",
            "account_currency",
            "quote_currency",
            "contract_multiplier",
            "spread_round_trip_price_units",
            "commission_round_trip_price_units",
            "slippage_round_trip_price_units",
            "financing_horizon_price_units",
            "fx_to_account_currency",
            "source",
            "observed_at",
            "valid_until",
        )
        self.assertEqual(self.manifest["schema_version"], 1)
        for name, record in self.manifest["instruments"].items():
            with self.subTest(instrument=name):
                self.assertEqual(record["status"], "blocked")
                for field in required:
                    self.assertIsNone(record[field], f"{name}.{field} must not be guessed")

    def test_manifest_declares_signal_only_execution_boundary(self):
        self.assertFalse(self.manifest["broker_execution_available"])
        self.assertEqual(self.manifest["market_data_sources"]["default"], "Yahoo Finance")
        self.assertFalse(self.manifest["market_data_sources"]["provides_executable_bid_ask"])


if __name__ == "__main__":
    unittest.main()
