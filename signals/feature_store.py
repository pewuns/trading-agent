"""Append-only persistence for signal feature vectors."""

import json


def append_feature_record(
    signal_key, features, name, direction, confidence, timestamp,
    file_path, logger,
):
    """Append one feature-store JSONL record without altering its schema."""
    try:
        with open(file_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps({
                'key': signal_key,
                'name': name,
                'direction': direction,
                'confidence': confidence,
                'features': features,
                'timestamp': timestamp,
            }, ensure_ascii=False) + "\n")
        return True
    except Exception as e:
        logger.error(f"Nie udało się zapisać do {file_path}: {e}")
        return False
