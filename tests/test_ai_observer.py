import json
import tempfile
import unittest
from pathlib import Path

from ai_observer import (
    AIObserver, AppendOnlyAuditLog, compare_selections,
    sanitize_pre_outcome_signal,
)


class AIObserverTests(unittest.TestCase):
    def setUp(self):
        self.signal = {
            "signal_id": "sig-001",
            "instrument": "DAX",
            "timeframe": "1h",
            "timestamp": "2026-12-07T10:00:00Z",
            "market_regime": "TREND",
            "features": {"adx": 31.0, "atr_pct": 0.6, "trend_score": 0.9},
            "context": {"macro": "neutral", "news": []},
            "deterministic": {"decision": "SELECTED", "strategy_id": "trend_pullback"},
        }

    def test_outcome_fields_are_removed_before_observer_sees_signal(self):
        signal = dict(self.signal, outcome={"r": 3.0}, pnl=100, win=True)
        clean = sanitize_pre_outcome_signal(signal)
        self.assertNotIn("outcome", clean)
        self.assertNotIn("pnl", clean)
        self.assertNotIn("win", clean)
        self.assertEqual(clean["signal_id"], "sig-001")

    def test_rejects_signal_with_outcome_even_if_nested(self):
        signal = dict(self.signal, features={"adx": 31, "realized_return": 0.2})
        with self.assertRaises(ValueError):
            sanitize_pre_outcome_signal(signal, reject_outcome_fields=True)

    def test_observer_records_model_prompt_input_and_result_without_outcomes(self):
        seen = {}
        def evaluator(payload):
            seen.update(payload)
            return {"decision": "SELECT", "score": 0.8, "confidence": 0.7,
                    "reasoning": ["trend alignment"], "model": "fixture-model"}
        observer = AIObserver(evaluator, model="fixture-model", prompt_version="v1")
        result = observer.evaluate(self.signal)
        self.assertEqual(result["signal_id"], "sig-001")
        self.assertEqual(result["ai_decision"], "SELECT")
        self.assertEqual(result["prompt_version"], "v1")
        self.assertIn("input_sha256", result)
        self.assertNotIn("outcome", seen["signal"])
        self.assertFalse(result["execution_enabled"])

    def test_invalid_ai_decision_fails_closed(self):
        observer = AIObserver(lambda _: {"decision": "BUY_NOW", "score": 9}, model="m")
        with self.assertRaises(ValueError):
            observer.evaluate(self.signal)

    def test_audit_log_is_append_only_and_hash_chained(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = AppendOnlyAuditLog(Path(tmp) / "observer.jsonl")
            first = log.append({"signal_id": "a", "ai_decision": "SELECT"})
            second = log.append({"signal_id": "b", "ai_decision": "ABSTAIN"})
            self.assertEqual(second["previous_hash"], first["record_hash"])
            self.assertTrue(log.verify()["valid"])
            with (Path(tmp) / "observer.jsonl").open("a") as handle:
                handle.write(json.dumps({"tampered": True}) + "\\n")
            self.assertFalse(log.verify()["valid"])

    def test_comparison_uses_identical_batch_and_reports_disagreement(self):
        records = [
            {"signal_id": "a", "instrument": "DAX", "deterministic_decision": "SELECT",
             "ai_decision": "ABSTAIN", "ai_score": 0.2},
            {"signal_id": "b", "instrument": "GOLD", "deterministic_decision": "NO_STRATEGY",
             "ai_decision": "SELECT", "ai_score": 0.8},
        ]
        result = compare_selections(records)
        self.assertEqual(result["n_signals"], 2)
        self.assertEqual(result["agreement_rate"], 0.0)
        self.assertEqual(result["deterministic_selected"], 1)
        self.assertEqual(result["ai_selected"], 1)
        self.assertEqual(result["disagreements"], 2)
        self.assertFalse(result["deployment_eligible"])


if __name__ == "__main__":
    unittest.main()
