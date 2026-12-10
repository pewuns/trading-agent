"""Circuit-breaker bookkeeping for closed paper signals."""


def record_closed_trade(
    *, circuit_breaker, outcome, exit_reason, gross_r, closed_at,
    should_record_stats,
):
    """Record eligible closed outcomes using gross paper R.

    Execution costs remain unverified, so the daily circuit breaker continues
    to consume gross R. Preserve the existing short-circuit gate order.
    """
    if outcome not in ("win", "loss") and exit_reason != "session_end":
        return False
    if circuit_breaker is None or not should_record_stats():
        return False
    circuit_breaker.record_trade(gross_r, timestamp=closed_at)
    return True
