"""Online logistic-regression model for technical feature weights."""


class FeatureWeights:
    """Persist and update a logistic model from validated outcome samples."""

    SCHEMA_VERSION = 2
    FEATURE_NAMES = [
        "sma20", "sma50", "rsi", "vwap", "support_resistance_reaction",
        "pattern", "order_flow", "poc", "mtf_trend", "news_sentiment",
        "macro_sentiment", "chart_ai_sentiment",
    ]

    def __init__(self, file_path, logger, min_samples, exp_fn, isfinite_fn):
        self.file_path = file_path
        self.logger = logger
        self.min_samples = min_samples
        self.exp_fn = exp_fn
        self.isfinite_fn = isfinite_fn
        state = self.load()
        self.weights = state["weights"]
        self.bias = state["bias"]
        self.n_samples = state["n_samples"]
        self.processed_update_ids = set(state.get("processed_update_ids", []))
        self.base_learning_rate = 0.05

    def load(self):
        import json
        import os

        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, "r") as handle:
                    state = json.load(handle)
                    if state.get("schema_version") != self.SCHEMA_VERSION:
                        self.logger.info(
                            "FeatureWeights: resetuję niezgodny/legacy schema; "
                            "stary model używał innej semantyki S/R i kosztów."
                        )
                        return {
                            "weights": {
                                feature: 0.0 for feature in self.FEATURE_NAMES
                            },
                            "bias": 0.0,
                            "n_samples": 0,
                            "processed_update_ids": [],
                        }
                    state.setdefault("processed_update_ids", [])
                    return state
        except Exception as exc:
            self.logger.warning(
                f"Nie udało się wczytać {self.file_path}: {exc}"
            )
        return {
            "weights": {
                feature: 0.0 for feature in self.FEATURE_NAMES
            },
            "bias": 0.0,
            "n_samples": 0,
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
                        "bias": self.bias,
                        "n_samples": self.n_samples,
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

    def is_ready(self):
        return self.n_samples >= self.min_samples

    def predict_proba_up(self, features):
        z = self.bias + sum(
            self.weights.get(key, 0.0) * value
            for key, value in features.items()
        )
        z = max(-30.0, min(30.0, z))
        return 1.0 / (1.0 + self.exp_fn(-z))

    def update(self, features, went_up, weight=1.0, update_id=None):
        """Apply one validated SGD sample, optionally with reduced sample weight."""
        if type(went_up) is not bool:
            raise TypeError("went_up must be bool")
        if (
            not isinstance(weight, (int, float))
            or isinstance(weight, bool)
            or not self.isfinite_fn(weight)
            or not 0 < weight <= 1
        ):
            raise ValueError("weight must be finite and in (0, 1]")
        if not isinstance(features, dict) or any(
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not self.isfinite_fn(value)
            for value in features.values()
        ):
            raise ValueError("features must contain only finite numeric values")
        if (
            update_id is not None
            and str(update_id) in self.processed_update_ids
        ):
            return False
        target = 1.0 if went_up else 0.0
        probability = self.predict_proba_up(features)
        error = probability - target
        learning_rate = (
            self.base_learning_rate
            / (1 + self.n_samples / 50)
            * weight
        )
        for key, value in features.items():
            self.weights[key] = (
                self.weights.get(key, 0.0)
                - learning_rate * error * value
            )
        self.bias -= learning_rate * error
        self.n_samples += weight
        if update_id is not None:
            self.processed_update_ids.add(str(update_id))
        self.save()
        return True
