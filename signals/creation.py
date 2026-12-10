"""Post-persistence recording for newly opened signals."""


def record_signal_creation(
    signal, *, ledger, append_features, feature_store_file, log_signal
):
    """Record a successfully persisted and archived signal in dependent stores.

    Callers retain responsibility for persistence and delivery confirmation.
    This function preserves the established ledger -> feature store -> mode log
    ordering and receives dependencies explicitly.
    """
    ledger.record("signal_created", signal["signal_id"], signal)
    append_features(
        signal["key"], signal.get("features", {}), signal["name"],
        signal["direction"], signal["confidence"], signal["timestamp"],
        file_path=feature_store_file,
    )
    log_signal(signal)
