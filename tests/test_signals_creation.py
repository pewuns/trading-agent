import unittest

from signals.creation import record_signal_creation


class SignalCreationRecordingTests(unittest.TestCase):
    def test_records_ledger_then_feature_store_then_mode_log(self):
        calls = []
        signal = {
            "signal_id": "sig-1",
            "key": "BTC_LONG",
            "features": {"rsi": 0.7},
            "name": "BITCOIN",
            "direction": "LONG",
            "confidence": 0.82,
            "timestamp": "2026-12-10T00:00:00+00:00",
        }

        record_signal_creation(
            signal,
            ledger=type("Ledger", (), {
                "record": lambda self, event, key, payload:
                    calls.append(("ledger", event, key, payload))
            })(),
            append_features=lambda *args, **kwargs:
                calls.append(("features", args, kwargs)),
            feature_store_file="state/features.jsonl",
            log_signal=lambda item: calls.append(("mode_log", item)),
        )

        self.assertEqual([call[0] for call in calls], [
            "ledger", "features", "mode_log"
        ])
        self.assertEqual(calls[0][1:3], ("signal_created", "sig-1"))
        self.assertEqual(calls[0][3], signal)
        self.assertEqual(calls[1][1], (
            "BTC_LONG", {"rsi": 0.7}, "BITCOIN", "LONG", 0.82,
            "2026-12-10T00:00:00+00:00",
        ))
        self.assertEqual(calls[1][2], {"file_path": "state/features.jsonl"})
        self.assertEqual(calls[2][1], signal)

    def test_missing_optional_features_are_passed_as_empty_mapping(self):
        calls = []
        signal = {
            "signal_id": "sig-2", "key": "ETH_SHORT", "name": "ETHEREUM",
            "direction": "SHORT", "confidence": 0.7, "timestamp": "t",
        }
        record_signal_creation(
            signal,
            ledger=type("Ledger", (), {
                "record": lambda self, *args: calls.append(("ledger", args))
            })(),
            append_features=lambda *args, **kwargs: calls.append(("features", args, kwargs)),
            feature_store_file="features.jsonl",
            log_signal=lambda item: calls.append(("mode_log", item)),
        )
        self.assertEqual(calls[1][1][1], {})


if __name__ == "__main__":
    unittest.main()
