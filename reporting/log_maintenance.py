"""Daily orchestration for runtime JSONL log retention."""

import json
import os
import tempfile
from datetime import datetime, timezone


def maintain_runtime_logs(
    *,
    state_file,
    log_files,
    rotate_log,
    now_utc=None,
    logger,
):
    """Rotate runtime logs once per UTC day and persist completion atomically."""
    now_utc = now_utc or (lambda: datetime.now(timezone.utc))
    today = now_utc().date().isoformat()

    try:
        with open(state_file, "r", encoding="utf-8") as handle:
            if json.load(handle).get("last_maintenance_date") == today:
                return
    except FileNotFoundError:
        pass
    except (OSError, json.JSONDecodeError, AttributeError) as exc:
        logger.warning(f"Nie udało się odczytać {state_file}: {exc}")

    for path in log_files:
        if not rotate_log(
            path, days_to_keep=30, max_summary_days=365
        ):
            return

    temp_path = None
    try:
        directory = os.path.dirname(os.path.abspath(state_file))
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".log-maintenance-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = handle.name
            json.dump(
                {"last_maintenance_date": today},
                handle,
                separators=(",", ":"),
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, state_file)
    except OSError as exc:
        logger.error(f"Nie udało się zapisać {state_file}: {exc}")
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
