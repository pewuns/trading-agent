"""Persistence and verified-cost performance statistics for risk sizing."""


class PerformanceStats:
    """Track settled outcomes while excluding records without verified costs."""

    def __init__(self, file_path, logger, default_min_samples):
        self.file_path = file_path
        self.logger = logger
        self.default_min_samples = default_min_samples
        self.records = self.load()

    def load(self):
        import json
        import os

        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, "r", encoding="utf-8") as handle:
                    return json.load(handle)
        except Exception as exc:
            self.logger.warning(
                f"Nie udało się wczytać {self.file_path}: {exc}"
            )
        return []

    def save(self):
        import json

        try:
            with open(self.file_path, "w", encoding="utf-8") as handle:
                json.dump(self.records[-1000:], handle, indent=2)
        except Exception as exc:
            self.logger.error(
                f"Nie udało się zapisać {self.file_path}: {exc}"
            )

    def record(
        self,
        outcome,
        r_multiple,
        signal_id=None,
        market=None,
        costs_verified=False,
    ):
        if outcome not in ("win", "loss", "timeout"):
            return
        if signal_id and any(
            record.get("signal_id") == signal_id
            for record in self.records
        ):
            return False
        record = {
            "outcome": outcome,
            "r_multiple": r_multiple,
            "signal_id": signal_id,
            "costs_verified": bool(costs_verified),
        }
        if market:
            record["market"] = str(market).upper()
        self.records.append(record)
        self.save()
        return True

    def get_stats(self, min_samples=None, market=None):
        if min_samples is None:
            min_samples = self.default_min_samples
        records = [
            record
            for record in self.records
            if record.get("costs_verified") is True
        ]
        if market is not None:
            market_key = str(market).upper()
            records = [
                record
                for record in records
                if str(record.get("market", "")).upper() == market_key
            ]
        settled = [
            record
            for record in records
            if record.get("outcome") in ("win", "loss")
        ]
        if len(settled) < min_samples:
            return None
        wins = [
            record["r_multiple"]
            for record in settled
            if record["outcome"] == "win"
        ]
        losses = [
            abs(record["r_multiple"])
            for record in settled
            if record["outcome"] == "loss"
        ]
        if not wins or not losses:
            return None
        win_rate = len(wins) / (len(wins) + len(losses))
        avg_win_r = sum(wins) / len(wins)
        avg_loss_r = sum(losses) / len(losses)
        return win_rate, avg_win_r, avg_loss_r
