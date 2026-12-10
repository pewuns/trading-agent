"""Persistent adaptive weights for timeframe trend agreement."""


class TimeframeWeights:
    """Learn normalized timeframe weights from resolved win/loss outcomes."""

    SCHEMA_VERSION = 2
    MIN_WEIGHT = 0.05
    MAX_WEIGHT = 0.5
    LEARNING_RATE = 0.03

    def __init__(self, file_path, timeframes, logger, sqrt_fn):
        self.file_path = file_path
        self.timeframes = timeframes
        self.logger = logger
        self.sqrt_fn = sqrt_fn
        state = self.load()
        self.weights = state["weights"]
        self.update_counts = state["update_counts"]
        self.processed_update_ids = set(state.get("processed_update_ids", []))

    def load(self):
        import json
        import os

        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, "r") as handle:
                    loaded = json.load(handle)
                    if loaded.get("schema_version") != self.SCHEMA_VERSION:
                        self.logger.info(
                            "TimeframeWeights: resetuję stare wagi po zmianie triggera wejścia."
                        )
                        loaded = {
                            "weights": {},
                            "update_counts": {},
                            "processed_update_ids": [],
                        }
                    # Backward compatibility within the current schema.
                    if "weights" not in loaded:
                        loaded = {"weights": loaded, "update_counts": {}}
                    loaded.setdefault("processed_update_ids", [])
                    for timeframe, config in self.timeframes.items():
                        loaded["weights"].setdefault(
                            timeframe, config["default_weight"]
                        )
                        loaded["update_counts"].setdefault(timeframe, 0)
                    return loaded
        except Exception as exc:
            self.logger.warning(
                f"Nie udało się wczytać {self.file_path}: {exc}"
            )
        return {
            "weights": {
                timeframe: config["default_weight"]
                for timeframe, config in self.timeframes.items()
            },
            "update_counts": {
                timeframe: 0 for timeframe in self.timeframes
            },
            "processed_update_ids": [],
        }

    def save(self):
        import json

        try:
            with open(self.file_path, "w") as handle:
                json.dump(
                    {
                        "schema_version": self.SCHEMA_VERSION,
                        "weights": self.weights,
                        "update_counts": self.update_counts,
                        "processed_update_ids": sorted(
                            self.processed_update_ids
                        )[-5000:],
                    },
                    handle,
                    indent=2,
                )
        except Exception as exc:
            self.logger.error(
                f"Nie udało się zapisać {self.file_path}: {exc}"
            )

    def get_weights(self):
        return self.weights

    def update_from_outcome(self, signal, outcome):
        if outcome not in ("win", "loss"):
            return
        update_id = signal.get("signal_id")
        if update_id and update_id in getattr(
            self, "processed_update_ids", set()
        ):
            return
        timeframe_trends = signal.get("timeframe_trends", {})
        direction = signal.get("direction")
        expected_trend = "UP" if direction == "LONG" else "DOWN"
        sign = 1 if outcome == "win" else -1

        for timeframe, trend in timeframe_trends.items():
            if timeframe not in self.weights:
                continue
            count = self.update_counts.get(timeframe, 0)
            effective_lr = self.LEARNING_RATE / self.sqrt_fn(1 + count)
            if trend == expected_trend:
                delta = sign * effective_lr
            else:
                delta = -sign * effective_lr * 0.5
            self.weights[timeframe] = max(
                self.MIN_WEIGHT,
                min(
                    self.MAX_WEIGHT,
                    self.weights[timeframe] + delta,
                ),
            )
            self.update_counts[timeframe] = count + 1

        if update_id:
            self.processed_update_ids.add(str(update_id))
        total = sum(self.weights.values())
        if total > 0:
            for timeframe in self.weights:
                self.weights[timeframe] /= total
        self.save()
        self.logger.info(
            f"Wagi interwałów zaktualizowane po sygnale "
            f"{signal.get('name')} ({outcome}): {self.weights}"
        )
