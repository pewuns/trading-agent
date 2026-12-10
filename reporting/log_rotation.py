"""JSONL retention and daily summary aggregation helpers."""

import json
import os
import re
import tempfile
from datetime import datetime, timedelta

import pytz


def rotation_breakdown_key(file_path, record):
    basename = os.path.basename(file_path)
    if "data_fetch_errors" in basename:
        source = record.get("source") or "?"
        status = record.get("status_code")
        detail = str(record.get("reason") or record.get("error") or "")
        status_match = re.search(r"\bHTTP\s+(\d{3})\b", detail)
        if status or status_match:
            category = f"HTTP {status or status_match.group(1)}"
        elif "brak " in detail.lower():
            category = "missing_key"
        else:
            error_type = re.match(
                r"([A-Za-z][A-Za-z0-9_]*(?:Error|Exception|Timeout))\b",
                detail,
            )
            category = error_type.group(1) if error_type else "other"
        return f"{source}:{category}"
    if "shadow_scoring" in basename:
        production = record.get("production_direction") or "NONE"
        shadow = record.get("signal_engine_direction") or "NONE"
        return f"production={production},signal_engine={shadow}"
    parts = (
        record.get("stage") or "?",
        record.get("reason") or "?",
        record.get("name") or "?",
    )
    return ":".join(str(part) for part in parts)


def write_rotation_summaries(
    summary_path, new_counts, max_days=365, *, logger, now_fn=None
):
    now_fn = now_fn or (lambda: datetime.now(pytz.utc))
    cutoff_date = (now_fn() - timedelta(days=max_days)).date()
    totals = {}
    breakdowns = {}
    invalid_lines = []
    if not new_counts and not os.path.exists(summary_path):
        return True
    if os.path.exists(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        record = json.loads(line)
                        date = datetime.strptime(
                            record["date"], "%Y-%m-%d"
                        ).date()
                        if date < cutoff_date:
                            continue
                        key = date.isoformat()
                        totals[key] = totals.get(key, 0) + int(
                            record.get("total", 0)
                        )
                        day_breakdown = breakdowns.setdefault(key, {})
                        for category, count in record.get(
                            "breakdown", {}
                        ).items():
                            day_breakdown[category] = (
                                day_breakdown.get(category, 0) + int(count)
                            )
                    except (
                        json.JSONDecodeError,
                        KeyError,
                        TypeError,
                        ValueError,
                        AttributeError,
                    ):
                        logger.warning(
                            f"Pominięto nieprawidłowy wpis podsumowania w {summary_path}"
                        )
                        invalid_lines.append(
                            line if line.endswith("\n") else line + "\n"
                        )
        except OSError as exc:
            logger.error(
                f"Nie udało się odczytać podsumowania {summary_path}: {exc}"
            )
            return False

    for day, categories in new_counts.items():
        if datetime.strptime(day, "%Y-%m-%d").date() < cutoff_date:
            continue
        totals[day] = sum(categories.values())
        breakdowns[day] = dict(categories)

    temp_path = None
    try:
        directory = os.path.dirname(os.path.abspath(summary_path))
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".log-summary-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = handle.name
            for day in sorted(totals):
                handle.write(
                    json.dumps(
                        {
                            "date": day,
                            "total": totals[day],
                            "breakdown": breakdowns.get(day, {}),
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
            handle.writelines(invalid_lines)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, summary_path)
        return True
    except OSError as exc:
        logger.error(
            f"Nie udało się zapisać podsumowania rotacji {summary_path}: {exc}"
        )
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
        return False


def rotate_jsonl_log(
    file_path,
    days_to_keep=30,
    max_summary_days=365,
    *,
    logger,
    now_fn=None,
):
    """Keep recent JSONL records; aggregate older records by day and category."""
    now_fn = now_fn or (lambda: datetime.now(pytz.utc))
    summary_path = (
        file_path[: -len(".jsonl")] + "_summary.jsonl"
        if file_path.endswith(".jsonl")
        else file_path + ".summary.jsonl"
    )
    if not os.path.exists(file_path):
        return write_rotation_summaries(
            summary_path, {}, max_summary_days, logger=logger, now_fn=now_fn
        )

    cutoff = now_fn() - timedelta(days=days_to_keep)
    kept_lines = []
    old_by_day = {}
    try:
        with open(file_path, "r", encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    kept_lines.append(
                        raw_line if raw_line.endswith("\n") else raw_line + "\n"
                    )
                    continue
                timestamp = (
                    record.get("timestamp") if isinstance(record, dict) else None
                )
                try:
                    record_time = datetime.fromisoformat(timestamp)
                    if record_time.tzinfo is None:
                        record_time = pytz.utc.localize(record_time)
                    else:
                        record_time = record_time.astimezone(pytz.utc)
                except (TypeError, ValueError, OverflowError):
                    kept_lines.append(
                        raw_line if raw_line.endswith("\n") else raw_line + "\n"
                    )
                    continue
                if record_time >= cutoff:
                    kept_lines.append(
                        raw_line if raw_line.endswith("\n") else raw_line + "\n"
                    )
                else:
                    day = record_time.date().isoformat()
                    categories = old_by_day.setdefault(day, {})
                    category = rotation_breakdown_key(file_path, record)
                    categories[category] = categories.get(category, 0) + 1
    except OSError as exc:
        logger.error(f"Nie udało się przeczytać {file_path} do rotacji: {exc}")
        return False

    if old_by_day and not write_rotation_summaries(
        summary_path, old_by_day, max_summary_days, logger=logger, now_fn=now_fn
    ):
        return False

    if old_by_day:
        temp_path = None
        try:
            directory = os.path.dirname(os.path.abspath(file_path))
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=directory,
                prefix=".log-rotation-",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temp_path = handle.name
                handle.writelines(kept_lines)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, file_path)
        except OSError as exc:
            logger.error(f"Nie udało się nadpisać {file_path} po rotacji: {exc}")
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)
            return False
        collapsed = sum(
            sum(categories.values()) for categories in old_by_day.values()
        )
        logger.info(
            f"Rotacja {file_path}: zachowano {len(kept_lines)} wpisów, "
            f"zwinięto {collapsed} starszych do {summary_path}."
        )
    return True
