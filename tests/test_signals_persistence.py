import unittest
import uuid

from signals.persistence import normalize_stored_signals


class NormalizeStoredSignalsTests(unittest.TestCase):
    def test_preserves_existing_signal_ids_and_adds_legacy_keys(self):
        stored = {
            "legacy-key": {"signal_id": "existing-id", "name": "BTC"},
            "other-key": {"name": "ETH"},
        }

        result = normalize_stored_signals(stored)

        self.assertEqual(result["existing-id"]["key"], "legacy-key")
        expected_id = uuid.uuid5(
            uuid.NAMESPACE_URL, "other-key:"
        ).hex
        self.assertEqual(result[expected_id]["signal_id"], expected_id)
        self.assertEqual(result[expected_id]["key"], "other-key")

    def test_skips_non_dictionary_entries(self):
        result = normalize_stored_signals({
            "valid": {"name": "BTC"},
            "invalid": None,
            "also-invalid": ["not", "a", "signal"],
        })

        self.assertEqual(list(result), [
            uuid.uuid5(uuid.NAMESPACE_URL, "valid:").hex
        ])

    def test_builds_archive_record_with_original_signal_payload(self):
        from signals.persistence import build_archive_record

        signal = {"signal_id": "sig-1", "name": "BTC", "status": "open"}
        record = build_archive_record(
            "created", signal, "2026-12-10T12:30:00+00:00"
        )

        self.assertEqual(record, {
            "event": "created",
            "timestamp": "2026-12-10T12:30:00+00:00",
            "signal_id": "sig-1",
            "signal": signal,
        })
        self.assertIs(record["signal"], signal)

    def test_uses_timestamp_in_deterministic_legacy_id(self):
        stored = {"old": {"timestamp": "2026-01-02T03:04:05Z"}}

        first = normalize_stored_signals(stored)
        second = normalize_stored_signals(stored)

        expected = uuid.uuid5(
            uuid.NAMESPACE_URL, "old:2026-01-02T03:04:05Z"
        ).hex
        self.assertEqual(list(first), [expected])
        self.assertEqual(first, second)


class AtomicWriteSignalsTests(unittest.TestCase):
    def test_writes_json_and_replaces_destination_atomically(self):
        import json
        import logging
        import os
        import tempfile
        from signals.persistence import atomic_write_signals

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "signals.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('{"old": true}')
            signals = {"sig-1": {"name": "BTC", "status": "open"}}

            self.assertTrue(atomic_write_signals(path, signals, logging.getLogger("test")))
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), signals)
            self.assertEqual(os.listdir(directory), ["signals.json"])

    def test_cleans_temporary_file_when_replace_fails(self):
        import logging
        import os
        import tempfile
        from unittest.mock import patch
        from signals.persistence import atomic_write_signals

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "signals.json")
            with patch("os.replace", side_effect=OSError("replace failed")):
                self.assertFalse(atomic_write_signals(
                    path, {"sig": {}}, logging.getLogger("test")
                ))
            self.assertEqual(os.listdir(directory), [])


class AppendArchiveRecordTests(unittest.TestCase):
    def test_appends_jsonl_record_with_unicode_and_newline(self):
        import json
        import logging
        import os
        import tempfile
        from signals.persistence import append_archive_record

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "archive.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('{"event":"prior"}\\n')

            record = {"event": "closed", "signal": {"name": "ZŁOTO"}}
            self.assertTrue(append_archive_record(path, record, logging.getLogger("test")))

            with open(path, encoding="utf-8") as handle:
                lines = handle.readlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0]), {"event": "prior"})
            self.assertEqual(json.loads(lines[1]), record)

    def test_returns_false_and_logs_when_archive_cannot_be_written(self):
        import logging
        from unittest.mock import patch
        from signals.persistence import append_archive_record

        logger = logging.getLogger("archive-test")
        with patch("builtins.open", side_effect=OSError("disk unavailable")):
            self.assertFalse(append_archive_record(
                "/unavailable/archive.jsonl", {"event": "closed"}, logger
            ))


if __name__ == "__main__":
    unittest.main()
