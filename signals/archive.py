"""Append-only signal archive persistence."""

import json
import os


def append_archive_record(archive_path, record, logger):
    """Append one UTF-8 JSONL record and durably flush it."""
    try:
        with open(archive_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())
        return True
    except Exception as e:
        logger.error(f"Nie udało się zapisać do {archive_path}: {e}")
        return False
