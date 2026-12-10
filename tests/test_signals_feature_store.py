import json
import logging
import os
import tempfile
import unittest
from unittest.mock import patch

from signals.feature_store import append_feature_record


class AppendFeatureRecordTests(unittest.TestCase):
    def test_appends_complete_jsonl_payload_and_preserves_existing_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "features.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('{"prior":true}\n')

            features = {"rsi": 51.2, "symbol": "ZŁOTO"}
            result = append_feature_record(
                "BTC_LONG", features, "BITCOIN", "LONG", 0.83,
                "2026-12-10T12:00:00+00:00", path, logging.getLogger("test"),
            )

            self.assertTrue(result)
            with open(path, encoding="utf-8") as handle:
                lines = handle.readlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0]), {"prior": True})
            self.assertEqual(json.loads(lines[1]), {
                "key": "BTC_LONG",
                "name": "BITCOIN",
                "direction": "LONG",
                "confidence": 0.83,
                "features": features,
                "timestamp": "2026-12-10T12:00:00+00:00",
            })

    def test_returns_false_and_logs_when_file_cannot_be_written(self):
        logger = logging.getLogger("feature-store-test")
        with patch("builtins.open", side_effect=OSError("disk unavailable")):
            self.assertFalse(append_feature_record(
                "BTC_LONG", {}, "BITCOIN", "LONG", 0.5,
                "2026-12-10T12:00:00+00:00", "/unavailable/features.jsonl",
                logger,
            ))


if __name__ == "__main__":
    unittest.main()
