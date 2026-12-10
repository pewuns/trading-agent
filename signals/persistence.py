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
