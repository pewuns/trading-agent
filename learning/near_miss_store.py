"""JSON state-store helpers for pending near-miss learning samples."""


def load_near_miss_data(file_path, logger):
    import json
    import os

    try:
        if os.path.exists(file_path):
            with open(file_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
                if isinstance(data, dict):
                    return data
                logger.warning(
                    f"Nieprawidłowy format danych w {file_path}; "
                    "oczekiwano obiektu JSON."
                )
    except Exception as exc:
        logger.warning(f"Nie udało się wczytać {file_path}: {exc}")
    return {}


def save_near_miss_data(file_path, data, dirty, logger):
    import json
    import os
    import tempfile

    if not dirty:
        return True
    temp_path = None
    try:
        directory = os.path.dirname(os.path.abspath(file_path))
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".near-miss-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = handle.name
            json.dump(
                data, handle, ensure_ascii=False, separators=(",", ":")
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, file_path)
        return True
    except Exception as exc:
        logger.error(f"Nie udało się zapisać {file_path}: {exc}")
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
        return False


def cleanup_near_miss_data(
    data, now, ttl_hours, max_pending, as_utc_datetime
):
    from datetime import OverflowError

    kept = {}
    for key, item in data.items():
        try:
            age = (
                now - as_utc_datetime(item["created_at"])
            ).total_seconds() / 3600
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if 0 <= age < ttl_hours:
            kept[key] = item
    if len(kept) > max_pending:
        kept = dict(
            sorted(
                kept.items(),
                key=lambda pair: as_utc_datetime(
                    pair[1]["created_at"]
                ),
            )[-max_pending:]
        )
    return kept
