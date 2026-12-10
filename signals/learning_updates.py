"""Signal outcome learning-ledger and model-update orchestration."""

from signals.learning import derive_learning_target


def apply_learning_updates(
    *, ledger, signal_id, signal, market, direction, outcome, exit_price,
    timeframe_weights, feature_weights, adaptive_threshold, performance_stats,
    should_update_weights, should_update_threshold, should_record_stats,
):
    """Persist the resolved outcome and apply only the existing gated updates.

    Dependencies and gates are supplied by the caller so this module remains
    independent of agent globals and easy to test in isolation.
    """
    ledger.record("outcome_resolved", signal_id, {
        "signal_id": signal_id, "market": market, "direction": direction,
        "outcome": outcome, "gross_r": signal["gross_r_multiple"],
        "net_r": signal.get("net_r_multiple"), "exit_price": exit_price,
        "exit_at": signal["closed_at"], "features": signal.get("features", {}),
        "timeframe_trends": signal.get("timeframe_trends", {}),
    })

    if should_update_weights() and signal.get("costs_verified"):
        already_updated = signal_id in getattr(
            timeframe_weights, "processed_update_ids", set()
        )
        timeframe_weights.update_from_outcome(signal, outcome)
        if (not already_updated
                and signal_id in getattr(timeframe_weights, "processed_update_ids", set())):
            ledger.record("model_update", f"{signal_id}:timeframe", {
                "signal_id": signal_id, "model": "TimeframeWeights",
            })

    if (outcome in ("win", "loss", "timeout") and feature_weights is not None
            and signal.get("features") and signal.get("costs_verified")
            and should_update_weights()):
        target = derive_learning_target(direction, signal.get("r_multiple"))
        if target is not None:
            went_up, sample_weight = target
            updated = feature_weights.update(
                signal["features"], went_up, weight=sample_weight,
                update_id=signal_id,
            )
            if updated:
                ledger.record("model_update", f"{signal_id}:feature", {
                    "signal_id": signal_id, "model": "FeatureWeights",
                    "model_samples": feature_weights.n_samples,
                    "net_r": signal["r_multiple"], "sample_weight": sample_weight,
                    "target_went_up": went_up,
                })

    if (adaptive_threshold is not None and signal.get("costs_verified")
            and should_update_threshold()):
        adaptive_threshold.record_outcome(
            market, signal.get("confidence", 0), signal["r_multiple"],
            update_id=signal_id,
        )

    if (outcome in ("win", "loss", "timeout") and performance_stats is not None
            and signal.get("costs_verified") and should_record_stats()):
        performance_stats.record(
            outcome, signal["r_multiple"], signal_id=signal_id,
            market=market, costs_verified=True,
        )
