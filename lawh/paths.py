"""Where Lawh keeps its files: %APPDATA%\\Lawh (override with LAWH_HOME, used by tests)."""

from __future__ import annotations

import os
from pathlib import Path


def app_dir() -> Path:
    override = os.environ.get("LAWH_HOME")
    if override:
        base = Path(override)
    else:
        base = Path(os.environ.get("APPDATA") or Path.home()) / "Lawh"
    base.mkdir(parents=True, exist_ok=True)
    return base


def logs_dir() -> Path:
    d = app_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d
