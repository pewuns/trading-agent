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

class CircuitBreaker:
    """Persist daily and weekly paper-R loss guard state."""

    def __init__(
        self, file_path, daily_loss_limit_r, weekly_loss_limit_r,
        as_utc_datetime, warsaw_day_bounds, logger, now_fn=None,
    ):
        from datetime import datetime, timezone

        self.file_path = file_path
        self.daily_loss_limit_r = daily_loss_limit_r
        self.weekly_loss_limit_r = weekly_loss_limit_r
        self.as_utc_datetime = as_utc_datetime
        self.warsaw_day_bounds = warsaw_day_bounds
        self.logger = logger
        self.now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self.state = self.load()

    def load(self):
        import json
        import os

        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, "r", encoding="utf-8") as handle:
                    return json.load(handle)
        except Exception as exc:
            self.logger.warning(f"Nie udało się wczytać {self.file_path}: {exc}")
        return {"trades": []}

    def save(self):
        import json
        from datetime import timedelta

        try:
            cutoff = (self.now_fn() - timedelta(days=90)).isoformat()
            self.state["trades"] = [
                trade for trade in self.state["trades"]
                if trade["timestamp"] >= cutoff
            ]
            with open(self.file_path, "w", encoding="utf-8") as handle:
                json.dump(self.state, handle, indent=2)
        except Exception as exc:
            self.logger.error(f"Nie udało się zapisać {self.file_path}: {exc}")

    def record_trade(self, r_multiple, timestamp=None):
        ts = timestamp or self.now_fn().isoformat()
        self.state["trades"].append({"timestamp": ts, "r_multiple": r_multiple})
        self.save()

    def _sum_r_since(self, since_dt):
        from datetime import datetime

        total = 0.0
        for trade in self.state["trades"]:
            try:
                if datetime.fromisoformat(trade["timestamp"]) >= since_dt:
                    total += trade["r_multiple"]
            except Exception:
                continue
        return total

    def is_tripped(self, now=None):
        now = self.as_utc_datetime(now or self.now_fn())
        day_start, week_start = self.warsaw_day_bounds(now)
        daily_r = self._sum_r_since(day_start)
        weekly_r = self._sum_r_since(week_start)
        if daily_r <= self.daily_loss_limit_r:
            return True, (
                f"Dzienny limit strat osiągnięty "
                f"({daily_r:.2f}R <= {self.daily_loss_limit_r}R)"
            )
        if weekly_r <= self.weekly_loss_limit_r:
            return True, (
                f"Tygodniowy limit strat osiągnięty "
                f"({weekly_r:.2f}R <= {self.weekly_loss_limit_r}R)"
            )
        return False, None
