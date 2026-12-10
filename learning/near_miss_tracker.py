"""Dependency-injected lifecycle orchestration for near-miss learning samples."""

import json


class NearMissTracker:
    """Maintain pending near-miss samples and resolve them against completed OHLC bars."""

    def __init__(
        self,
        *,
        file_path,
        logger,
        now_fn,
        as_utc_datetime,
        load_data,
        save_data,
        cleanup_data,
        ttl_hours,
        max_pending,
        learning_ledger_factory,
        learning_ledger_path,
        markets,
        get_price_data,
        ohlcv_bars,
        resolve_outcome,
        min_age_hours,
        max_age_hours,
        atr_sl_mult,
        atr_tp_mult,
        sample_weight,
        near_miss_log_file,
        append_log_record=None,
    ):
        self.file_path = file_path
        self.logger = logger
        self.now_fn = now_fn
        self.as_utc_datetime = as_utc_datetime
        self.load_data = load_data
        self.save_data = save_data
        self.cleanup_data = cleanup_data
        self.ttl_hours = ttl_hours
        self.max_pending = max_pending
        self.learning_ledger_factory = learning_ledger_factory
        self.learning_ledger_path = learning_ledger_path
        self.markets = markets
        self.get_price_data = get_price_data
        self.ohlcv_bars = ohlcv_bars
        self.resolve_outcome = resolve_outcome
        self.min_age_hours = min_age_hours
        self.max_age_hours = max_age_hours
        self.atr_sl_mult = atr_sl_mult
        self.atr_tp_mult = atr_tp_mult
        self.sample_weight = sample_weight
        self.near_miss_log_file = near_miss_log_file
        self.append_log_record = append_log_record or self._append_log_record
        self.data = self.load()
        self.dirty = False
        self.cleanup()

    def load(self):
        return self.load_data(self.file_path, self.logger)

    def save(self):
        success = self.save_data(
            self.file_path, self.data, self.dirty, self.logger
        )
        if success:
            self.dirty = False
        return success

    def cleanup(self, now=None):
        now = now or self.now_fn()
        kept = self.cleanup_data(
            self.data,
            now,
            ttl_hours=self.ttl_hours,
            max_pending=self.max_pending,
            as_utc_datetime=self.as_utc_datetime,
        )
        if kept != self.data:
            self.data = kept
            self.dirty = True

    def add(self, name, direction, confidence, entry, atr, features):
        key = f"{name}_{self.now_fn().isoformat()}"
        self.data[key] = {
            "signal_id": key,
            "name": name,
            "direction": direction,
            "confidence": confidence,
            "entry": entry,
            "atr": atr,
            "features": features,
            "costs_verified": False,
            "created_at": self.now_fn().isoformat(),
        }
        self.dirty = True
        self.cleanup()
        self.learning_ledger_factory(self.learning_ledger_path).record(
            "signal_created",
            f"near-miss:{key}",
            {
                "signal_id": key,
                "source": "near_miss",
                "market": name,
                "direction": direction,
                "confidence": confidence,
                "features": features,
            },
        )

    def evaluate(self, feature_weights, now=None):
        """Resolve mature samples and train only when their costs are verified."""
        now = now or self.now_fn()
        resolved_keys = []
        n_evaluated = 0
        n_trained = 0
        data_by_name = {}

        for key, item in list(self.data.items()):
            try:
                created_at = self.as_utc_datetime(item["created_at"])
            except (KeyError, TypeError, ValueError, OverflowError):
                resolved_keys.append(key)
                continue

            age_hours = (now - created_at).total_seconds() / 3600
            if age_hours < self.min_age_hours:
                continue

            market_info = self.markets.get(item["name"])
            if not market_info:
                resolved_keys.append(key)
                continue

            name = item["name"]
            if name not in data_by_name:
                data_by_name[name] = self.get_price_data(
                    name, market_info["symbol"], "15m", "5d"
                )[0]
            data = data_by_name[name]
            if not data or not data["prices"]:
                if age_hours >= self.max_age_hours:
                    resolved_keys.append(key)
                continue

            direction = item["direction"]
            outcome, exit_price = self.resolve_outcome(
                item,
                self.ohlcv_bars(data),
                created_at=created_at,
                now=now,
                age_hours=age_hours,
                max_age_hours=self.max_age_hours,
                atr_sl_mult=self.atr_sl_mult,
                atr_tp_mult=self.atr_tp_mult,
                last_price=data["prices"][-1],
            )

            if outcome in ("win", "loss"):
                went_up = (
                    (direction == "LONG" and outcome == "win")
                    or (direction == "SHORT" and outcome == "loss")
                )
                near_miss_id = item.get("signal_id", key)
                ledger = self.learning_ledger_factory(self.learning_ledger_path)
                ledger.record(
                    "outcome_resolved",
                    f"near-miss:{near_miss_id}",
                    {
                        "signal_id": near_miss_id,
                        "source": "near_miss",
                        "market": item["name"],
                        "direction": direction,
                        "outcome": outcome,
                        "exit_price": exit_price,
                        "costs_verified": bool(item.get("costs_verified", False)),
                    },
                )
                updated = False
                if item.get("costs_verified") is True:
                    updated = feature_weights.update(
                        item["features"],
                        went_up,
                        weight=self.sample_weight,
                        update_id=f"near-miss:{near_miss_id}:feature",
                    )
                if updated:
                    n_trained += 1
                    ledger.record(
                        "model_update",
                        f"near-miss:{near_miss_id}:feature",
                        {
                            "signal_id": near_miss_id,
                            "model": "FeatureWeights",
                            "source": "near_miss",
                            "model_samples": feature_weights.n_samples,
                        },
                    )
                n_evaluated += 1
                self.append_log_record(
                    {
                        "timestamp": now.isoformat(),
                        "name": item["name"],
                        "stage": "evaluated",
                        "reason": outcome,
                        "direction": direction,
                        "confidence": item["confidence"],
                    }
                )

            if outcome is not None:
                resolved_keys.append(key)

        for key in resolved_keys:
            self.data.pop(key, None)
        if resolved_keys:
            self.dirty = True
        self.cleanup(now)
        if n_evaluated:
            self.logger.info(
                f"Near-miss: rozstrzygnięto {n_evaluated} próbek; "
                f"do FeatureWeights przekazano {n_trained} z pełną weryfikacją kosztów."
            )

    def _append_log_record(self, record):
        try:
            with open(self.near_miss_log_file, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as exc:
            self.logger.error(
                f"Nie udało się zapisać ewaluacji near-miss: {exc}"
            )
