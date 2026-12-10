"""Persistence normalization helpers for stored signal records."""

import uuid


def normalize_stored_signals(stored):
    """Normalize legacy signal mappings without changing their identifiers."""
    signals = {}
    for old_key, old_signal in stored.items():
        if not isinstance(old_signal, dict):
            continue
        signal = dict(old_signal)
        signal_id = signal.get('signal_id') or uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"{old_key}:{signal.get('timestamp', '')}",
        ).hex
        signal['signal_id'] = signal_id
        signal.setdefault('key', old_key)
        signals[signal_id] = signal
    return signals


def build_archive_record(event, signal, timestamp):
    """Build the immutable archive payload without performing file I/O."""
    return {
        'event': event,
        'timestamp': timestamp,
        'signal_id': signal['signal_id'],
        'signal': signal,
    }


def atomic_write_signals(file_path, signals, logger):
    """Atomically persist signal state using a same-directory temporary file."""
    import json
    import os
    import tempfile

    temp_path = None
    try:
        directory = os.path.dirname(os.path.abspath(file_path))
        with tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', dir=directory,
            prefix='.signals-', suffix='.tmp', delete=False,
        ) as f:
            temp_path = f.name
            json.dump(signals, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, file_path)
        return True
    except Exception as e:
        logger.error(f"Nie udało się zapisać {file_path}: {e}")
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
        return False
