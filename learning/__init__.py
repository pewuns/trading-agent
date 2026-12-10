"""Append-only audit ledger for signal -> outcome -> model update lineage.

This package keeps the historical `from learning import LearningLedger`
import while hosting focused learning components in submodules.
"""
import json
import logging
import os
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class LearningLedger:
    def __init__(self, file_path="learning_events.jsonl"):
        self.file_path = file_path
        self._keys = None

    def _load_keys(self):
        keys = set()
        if os.path.exists(self.file_path):
            with open(self.file_path, "r", encoding="utf-8") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                        keys.add((row.get("event"), row.get("event_id")))
                    except (ValueError, TypeError):
                        continue
        return keys

    def record(self, event, event_id, payload):
        if event not in ("signal_created", "outcome_resolved", "model_update"):
            raise ValueError("unsupported learning event")
        if not event_id:
            raise ValueError("event_id is required")
        if self._keys is None:
            self._keys = self._load_keys()
        key = (event, str(event_id))
        if key in self._keys:
            return False
        row = {
            "event": event,
            "event_id": str(event_id),
            "signal_id": payload.get("signal_id") or str(event_id).split(":", 1)[0],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        directory = os.path.dirname(os.path.abspath(self.file_path))
        os.makedirs(directory, exist_ok=True)
        try:
            with open(self.file_path, "a", encoding="utf-8") as stream:
                stream.write(
                    json.dumps(row, ensure_ascii=False, allow_nan=False) + "\\n"
                )
                stream.flush()
                os.fsync(stream.fileno())
        except (OSError, TypeError, ValueError) as error:
            logger.warning(
                "Learning ledger append failed for %s/%s: %s",
                event,
                event_id,
                error,
            )
            return False
        self._keys.add(key)
        return True
