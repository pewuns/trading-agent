"""Adaptive confidence-threshold calibration from verified outcome R."""


class AdaptiveThreshold:
    """Persist per-market thresholds calibrated from realized expectancy."""

    SCHEMA_VERSION = 2
    TARGET_EXPECTANCY_R = 0.1
    HISTORY_WINDOW = 200

    def __init__(
        self,
        file_path,
        logger,
        default_threshold,
        min_samples,
        isfinite_fn,
    ):
        self.file_path = file_path
        self.logger = logger
        self.default_threshold = default_threshold
        self.min_samples = min_samples
        self.isfinite_fn = isfinite_fn
        self.data = self.load()
        self.processed_update_ids = set(
            getattr(self, "_loaded_update_ids", [])
        )

    @property
    def DEFAULT(self):
        return self.default_threshold

    def load(self):
        import json
        import os

        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                    meta = data.pop("_meta", {})
                    if meta.get("schema_version") != self.SCHEMA_VERSION:
                        self._loaded_update_ids = []
                        self.logger.info(
                            "AdaptiveThreshold: resetuję historię z okresu "
                            "bez pełnej weryfikacji kosztów."
                        )
                        return {}
                    self._loaded_update_ids = meta.get(
                        "processed_update_ids", []
                    )
                    for entry in data.values():
                        entry["history"] = [
                            [float(confidence), float(r_multiple)]
                            for confidence, r_multiple in entry.get(
                                "history", []
                            )
                            if not isinstance(r_multiple, bool)
                            and isinstance(r_multiple, (int, float))
                        ]
                    return data
        except Exception as exc:
            self.logger.warning(
                f"Nie udało się wczytać {self.file_path}: {exc}"
            )
        return {}

    def save(self):
        import json

        try:
            payload = dict(self.data)
            payload["_meta"] = {
                "schema_version": self.SCHEMA_VERSION,
                "processed_update_ids": sorted(
                    self.processed_update_ids
                )[-5000:],
            }
            with open(self.file_path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
        except Exception as exc:
            self.logger.error(
                f"Nie udało się zapisać {self.file_path}: {exc}"
            )

    def get_threshold(self, market_name):
        entry = self.data.get(market_name)
        if (
            not entry
            or len(entry.get("history", [])) < self.min_samples
        ):
            return self.DEFAULT
        return entry.get("threshold", self.DEFAULT)

    def record_outcome(
        self, market_name, confidence, r_multiple, update_id=None
    ):
        if (
            not isinstance(r_multiple, (int, float))
            or isinstance(r_multiple, bool)
            or not self.isfinite_fn(r_multiple)
            or not isinstance(confidence, (int, float))
            or isinstance(confidence, bool)
            or not self.isfinite_fn(confidence)
            or not 0 <= confidence <= 1
        ):
            return False
        if (
            update_id is not None
            and str(update_id) in self.processed_update_ids
        ):
            return False
        entry = self.data.setdefault(
            market_name,
            {"threshold": self.DEFAULT, "history": []},
        )
        entry["history"].append(
            [float(confidence), float(r_multiple)]
        )
        entry["history"] = entry["history"][-self.HISTORY_WINDOW:]
        if len(entry["history"]) >= self.min_samples:
            entry["threshold"] = self._recalibrate(entry["history"])
        if update_id is not None:
            self.processed_update_ids.add(str(update_id))
        self.save()
        return True

    def _recalibrate(self, history):
        valid = [
            (float(confidence), float(r_multiple))
            for confidence, r_multiple in history
            if not isinstance(r_multiple, bool)
        ]
        candidates = sorted(
            set(round(confidence, 2) for confidence, _ in valid)
        )
        best = self.DEFAULT
        for threshold in candidates:
            subset = [
                r_multiple
                for confidence, r_multiple in valid
                if confidence >= threshold
            ]
            if len(subset) < 5:
                continue
            expectancy = sum(subset) / len(subset)
            if expectancy >= self.TARGET_EXPECTANCY_R:
                best = threshold
                break
        return best
