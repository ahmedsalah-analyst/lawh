"""Backup folders, the backup history, automatic-backup settings and clean-up.

Layout (the root can be changed in the settings; tests with LAWH_HOME use a folder inside it):

    <root>\\<connection>\\<database>\\<database>_<date>_<time>.sql      one database (manual or automatic)
    <root>\\<connection>\\كل القواعد\\<date>_<time>\\<database>.sql     «backup all databases»

The history is read from the files themselves (the header Lawh writes at the top), so it
stays right even if files are copied in or deleted by hand.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .paths import app_dir

ROOT_NAME = "لوح - نسخ احتياطية"
ALL_FOLDER = "كل القواعد"
DEFAULT_KEEP = 10
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


# ---------------------------------------------------------------- settings.json
def _documents() -> Path:
    try:
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:  # CSIDL_PERSONAL
            return Path(buf.value)
    except Exception:
        pass
    return Path.home() / "Documents"


def settings_file() -> Path:
    return app_dir() / "settings.json"


def load_settings() -> dict:
    try:
        data = json.loads(settings_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    tmp = settings_file().with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, settings_file())


def update_settings(**changes) -> dict:
    data = load_settings()
    for k, v in changes.items():
        if v is None:
            data.pop(k, None)
        else:
            data[k] = v
    save_settings(data)
    return data


def default_root() -> Path:
    if os.environ.get("LAWH_HOME"):
        return app_dir() / ROOT_NAME
    return _documents() / ROOT_NAME


def backup_root() -> Path:
    custom = load_settings().get("backup_dir")
    return Path(custom) if custom else default_root()


def keep_count() -> int:
    try:
        return max(1, min(999, int(load_settings().get("auto_keep", DEFAULT_KEEP))))
    except (TypeError, ValueError):
        return DEFAULT_KEEP


def auto_config(profile_id: str | None) -> dict:
    """{"dbs": [...], "every": "daily" | "weekly"} for a saved connection."""
    cfg = (load_settings().get("auto") or {}).get(profile_id or "") or {}
    every = cfg.get("every") if cfg.get("every") in ("daily", "weekly") else "daily"
    return {"dbs": [d for d in cfg.get("dbs") or [] if isinstance(d, str)], "every": every}


def set_auto_config(profile_id: str, dbs: list[str], every: str) -> None:
    data = load_settings()
    auto = data.get("auto") or {}
    auto[profile_id] = {"dbs": sorted(set(dbs), key=str.lower), "every": every if every in ("daily", "weekly") else "daily"}
    data["auto"] = auto
    save_settings(data)


def is_pending(profile_id: str | None) -> bool:
    return bool(profile_id) and bool((load_settings().get("auto_pending") or {}).get(profile_id))


def set_pending(profile_id: str | None, pending: bool) -> None:
    if not profile_id:
        return
    data = load_settings()
    p = data.get("auto_pending") or {}
    if pending:
        p[profile_id] = True
    else:
        p.pop(profile_id, None)
    data["auto_pending"] = p
    save_settings(data)


# ---------------------------------------------------------------- paths
def safe_folder(name: str, fallback: str = "بدون اسم") -> str:
    text = _BAD.sub("_", (name or "").strip()).rstrip(". ")[:80]
    return text or fallback


def connection_folder(connection: str) -> Path:
    return backup_root() / safe_folder(connection, "اتصال")


def db_folder(connection: str, db: str) -> Path:
    return connection_folder(connection) / safe_folder(db)


def new_backup_path(connection: str, db: str, now: dt.datetime | None = None) -> Path:
    now = now or dt.datetime.now()
    folder = db_folder(connection, db)
    base = f"{safe_folder(db)}_{now:%Y-%m-%d_%H%M}"
    path, n = folder / f"{base}.sql", 2
    while path.exists() or path.with_name(path.name + ".part").exists():
        path, n = folder / f"{base}_{n}.sql", n + 1
    return path


def new_all_folder(connection: str, now: dt.datetime | None = None) -> Path:
    now = now or dt.datetime.now()
    base = connection_folder(connection) / ALL_FOLDER
    folder, n = base / f"{now:%Y-%m-%d_%H%M}", 2
    while folder.exists():
        folder, n = base / f"{now:%Y-%m-%d_%H%M}_{n}", n + 1
    return folder


def inside_root(path: str | Path) -> bool:
    try:
        Path(path).resolve().relative_to(backup_root().resolve())
        return True
    except (ValueError, OSError):
        return False


# ---------------------------------------------------------------- history
@dataclass
class BackupFile:
    path: str
    name: str
    database: str
    created: str  # "YYYY-MM-DD HH:MM:SS" (local time of the machine that made it)
    size: int
    kind: str  # "manual" | "auto" | "all" | "other"
    complete: bool | None

    def to_dict(self) -> dict:
        return asdict(self)


def read_header(path: Path) -> BackupFile | None:
    """Quick look at a backup (first and last few KB only). None if it is not a .sql backup."""
    from .transfer.sqldump import COMPLETE_MARKER, HEADER_FIRST_LINE
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(2048).decode("utf-8", "replace").lstrip("﻿")
            f.seek(max(0, size - 1024))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    mtime = dt.datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0).isoformat(sep=" ")

    def field(key: str) -> str | None:
        m = re.search(rf"^-- {key}: (.+)$", head, re.M)
        return m.group(1).strip() if m else None

    if head.startswith(HEADER_FIRST_LINE):
        kind = field("Kind") or "manual"
        return BackupFile(str(path), path.name, field("Database") or path.parent.name, field("Created") or mtime,
                          size, kind if kind in ("manual", "auto", "all") else "manual", COMPLETE_MARKER in tail)
    if "-- MySQL dump" in head or "-- MariaDB dump" in head:
        return BackupFile(str(path), path.name, path.parent.name, mtime, size, "other", "-- Dump completed" in tail)
    return BackupFile(str(path), path.name, path.parent.name, mtime, size, "other", None)


def list_backups(connection: str, db: str | None = None) -> list[BackupFile]:
    """All backups of this connection (newest first), optionally of one database."""
    folder = connection_folder(connection)
    if not folder.exists():
        return []
    out = []
    for p in folder.rglob("*.sql"):
        b = read_header(p)
        if b and (db is None or b.database == db):
            out.append(b)
    out.sort(key=lambda b: (b.created, b.path), reverse=True)
    return out


def prune_auto(connection: str, db: str, keep: int | None = None) -> list[str]:
    """Delete the oldest automatic backups of ``db`` beyond ``keep``. Manual backups are never deleted."""
    keep = keep_count() if keep is None else keep
    autos = [b for b in list_backups(connection, db) if b.kind == "auto"]
    removed = []
    for b in autos[keep:]:
        try:
            Path(b.path).unlink()
            removed.append(b.path)
        except OSError:
            pass
    return removed


def is_due(last_created: str | None, every: str, now: dt.datetime | None = None) -> bool:
    """Daily: no backup yet today. Weekly: none in the last 7 days."""
    if not last_created:
        return True
    now = now or dt.datetime.now()
    try:
        last = dt.datetime.fromisoformat(last_created)
    except ValueError:
        return True
    if every == "weekly":
        return now - last >= dt.timedelta(days=7)
    return last.date() < now.date()


def due_databases(connection: str, profile_id: str | None, existing: list[str],
                  now: dt.datetime | None = None) -> list[str]:
    """Databases set for automatic backup that still exist and have no recent enough backup (any kind)."""
    cfg = auto_config(profile_id)
    if not profile_id or not cfg["dbs"]:
        return []
    have = {d.lower(): d for d in existing}
    history = list_backups(connection)
    out = []
    for db in cfg["dbs"]:
        real = have.get(db.lower())
        if real is None:
            continue
        last = next((b.created for b in history if b.database == real and b.complete is not False), None)
        if is_due(last, cfg["every"], now):
            out.append(real)
    return out
