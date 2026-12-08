"""Canonical filesystem paths for mutable runtime state and generated reports.

Legacy root-level files are moved lazily on first access. A collision is treated
as an error rather than silently overwriting either copy.
"""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath


def _safe_relative_name(name: str) -> Path:
    if not isinstance(name, str) or not name:
        raise ValueError("path name must be a non-empty relative path")
    pure = PurePosixPath(name)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ValueError("path must stay inside its managed directory")
    return Path(*pure.parts)


def _managed_path(name: str, *, root: Path | None, directory: str) -> Path:
    relative = _safe_relative_name(name)
    project_root = Path(root).resolve() if root is not None else Path(__file__).resolve().parent
    target_root = project_root / directory
    target = target_root / relative
    legacy = project_root / relative

    if legacy.exists() and target.exists():
        raise FileExistsError(
            f"both legacy and canonical paths exist: {legacy} and {target}; "
            "resolve the collision manually to avoid data loss"
        )
    if legacy.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(legacy, target)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
    return target


def state_path(name: str, *, root: Path | None = None) -> Path:
    """Return a path under state/, migrating a legacy root-level path safely."""
    return _managed_path(name, root=root, directory="state")


def report_path(name: str, *, root: Path | None = None) -> Path:
    """Return a path under reports/, migrating a legacy root-level report safely."""
    return _managed_path(name, root=root, directory="reports")
