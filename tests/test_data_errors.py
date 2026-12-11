import json
import logging
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from data.errors import append_data_error, log_missing_api_key_once


class DataErrorReportingTests(unittest.TestCase):
    def test_append_data_error_preserves_structured_context(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fetch-errors.jsonl"
            now = datetime(2026, 12, 11, 10, 30, tzinfo=timezone.utc)
            logger = logging.getLogger("data-errors-test")

            append_data_error(
                str(path), "cryptocompare", "BITCOIN", "BTC",
                "HTTP 503: unavailable", logger, now=now,
            )

            record = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(record, {
                "timestamp": now.isoformat(),
                "source": "cryptocompare",
                "name": "BITCOIN",
                "symbol": "BTC",
                "reason": "HTTP 503: unavailable",
            })

    def test_append_data_error_truncates_reason_and_logs_write_failure(self):
        logger = logging.getLogger("data-errors-failure-test")
        with patch("builtins.open", side_effect=OSError("disk unavailable")):
            with self.assertLogs(logger, level="ERROR"):
                append_data_error(
                    "/unavailable/errors.jsonl", "yahoo", "DAX", "^GDAXI",
                    "x" * 400, logger,
                )

    def test_missing_api_key_is_logged_once_per_key(self):
        logged = set()
        logger = logging.getLogger("missing-key-test")
        with patch("data.errors.append_data_error") as append:
            with self.assertLogs(logger, level="WARNING") as captured:
                log_missing_api_key_once(
                    logged, "twelvedata", "GOLD", "XAU/USD",
                    "TWELVEDATA_API_KEY", "/tmp/errors.jsonl", logger,
                )
                log_missing_api_key_once(
                    logged, "twelvedata", "GOLD", "XAU/USD",
                    "TWELVEDATA_API_KEY", "/tmp/errors.jsonl", logger,
                )

        self.assertEqual(len(captured.records), 1)
        append.assert_called_once()
        self.assertIn("TWELVEDATA_API_KEY", logged)


if __name__ == "__main__":
    unittest.main()
