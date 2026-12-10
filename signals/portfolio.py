"""Portfolio-level signal exposure limits.

These helpers only filter research signals; they do not submit or manage orders.
"""


def apply_cluster_limits(signals, correlation_clusters, max_per_cluster=2,
                         existing_counts=None):
    """Keep candidate order while enforcing per-correlation-cluster limits."""
    cluster_counts = dict(existing_counts or {})
    result = []
    for signal in signals:
        cluster = correlation_clusters.get(signal["name"], "other")
        if cluster_counts.get(cluster, 0) >= max_per_cluster:
            continue
        cluster_counts[cluster] = cluster_counts.get(cluster, 0) + 1
        result.append(signal)
    return result


def open_signal_cluster_counts(signals, correlation_clusters):
    """Count currently open signals by their configured correlation cluster."""
    counts = {}
    for signal in signals.values():
        if signal.get("status") != "open":
            continue
        cluster = correlation_clusters.get(signal.get("name"), "other")
        counts[cluster] = counts.get(cluster, 0) + 1
    return counts


__all__ = ["apply_cluster_limits", "open_signal_cluster_counts"]
