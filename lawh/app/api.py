"""The object exposed to JavaScript as ``window.pywebview.api``.

Every public method returns ``{"ok": True, "data": ...}`` or
``{"ok": False, "error": {"message", "details", "code", ...}}`` and never raises.
pywebview runs each call on its own thread; the Session lock serialises DB access,
and long imports/exports use a second connection so browsing stays responsive.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from .. import backup_paths
from ..db import ConnectionConfig, Session
from ..db.browse import PageRequest, fetch_page
from ..db.edit import ChangeSet, RowUpdate, apply_changes
from ..db.schema import TableInfo, count_rows, database_info, describe_table, list_databases, list_tables
from ..db.sql_runner import run_sql
from ..errors import LawhError, translate
from ..paths import logs_dir
from ..profiles import Profile, ProfileStore
from ..transfer.excel_reader import KIND_LABELS as FILE_KIND_LABELS
from ..transfer.excel_reader import FilePreview, preview
from ..transfer.exporter import export_database, export_table
from ..transfer.sqldump import Cancelled, dump_database
from ..transfer.sqlrestore import inspect_file, restore_file, suggest_name
from ..transfer.importer import ImportPlan, run_import, suggest_mapping, suggest_table_name
from .serialize import key_from_json, kind_label, to_json, value_from_ui

log = logging.getLogger("lawh.api")


def endpoint(fn: Callable) -> Callable:
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return {"ok": True, "data": fn(self, *args, **kwargs)}
        except LawhError as err:
            log.info("%s failed code=%s type=%s", fn.__name__, err.code, type(err).__name__)
            return {"ok": False, "error": err.to_dict()}
        except Exception as exc:  # last resort: never let a traceback reach the UI
            log.exception("%s crashed (%s)", fn.__name__, type(exc).__name__)
            return {"ok": False, "error": translate(exc).to_dict()}
    return wrapper


def _field(i: int) -> str:
    return f"c{i}"


class Api:
    def __init__(self, profiles: ProfileStore | None = None):
        self._profiles = profiles or ProfileStore()
        self._session: Session | None = None
        self._tables: dict[tuple[str, str], TableInfo] = {}
        self._previews: dict[tuple[str, str], FilePreview] = {}
        self._window = None
        self._unsaved = 0
        self._transfer_lock = threading.Lock()
        self._cancel = threading.Event()
        self._job: str | None = None  # "backup" | "restore" | "export" | "all" | "auto" while one runs
        self._label = ""
        self._profile_id: str | None = None  # automatic backups need a saved connection
        self._closing_ok = False  # set once the close-time backup is done or skipped
        self._skip_close = False

    def _attach(self, window) -> None:
        self._window = window

    # ------------------------------------------------------------------ helpers
    def _s(self) -> Session:
        if self._session is None or not self._session.connected:
            raise LawhError("انقطع الاتصال بالخادم. اتصل مرة أخرى.")
        return self._session

    def _table(self, db: str, table: str, refresh: bool = False) -> TableInfo:
        key = (db, table)
        if refresh or key not in self._tables:
            self._tables[key] = describe_table(self._s(), db, table)
        return self._tables[key]

    def _emit(self, event: str, payload: dict) -> None:
        if self._window is not None:
            try:
                self._window.evaluate_js(f"window.lawh && window.lawh.emit({json.dumps(event)}, {json.dumps(payload)})")
            except Exception:
                pass

    # ------------------------------------------------------------------ app
    @endpoint
    def app_info(self) -> dict:
        return {"version": __version__, "logs": str(logs_dir())}

    @endpoint
    def open_logs(self) -> None:
        os.startfile(logs_dir())  # type: ignore[attr-defined]

    @endpoint
    def show_in_folder(self, path: str) -> None:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    @endpoint
    def set_unsaved(self, count: int) -> None:
        self._unsaved = int(count or 0)

    def _has_unsaved(self) -> bool:
        return self._unsaved > 0

    @endpoint
    def log_client_error(self, message: str) -> None:
        log.warning("ui error: %s", str(message)[:500])

    # ------------------------------------------------------------------ connections
    @endpoint
    def list_profiles(self) -> list[dict]:
        out = []
        for p in self._profiles.list():
            out.append({"id": p.id, "name": p.name, "host": p.host, "port": p.port, "user": p.user,
                        "ssl": p.ssl, "last_database": p.last_database,
                        "has_password": bool(self._profiles.get_password(p.id))})
        return out

    @endpoint
    def delete_profile(self, profile_id: str) -> None:
        self._profiles.delete(profile_id)

    def _config(self, form: dict) -> tuple[ConnectionConfig, Profile | None]:
        try:
            port = int(str(form.get("port") or "3306").strip())
        except ValueError:
            raise LawhError("رقم المنفذ يجب أن يكون رقماً، مثل 3306.") from None
        password = form.get("password") or ""
        profile = None
        if form.get("profile_id"):
            profile = self._profiles.get(form["profile_id"])
            if not password:
                password = self._profiles.get_password(profile.id) or ""
        cfg = ConnectionConfig(host=(form.get("host") or "").strip(), port=port,
                               user=(form.get("user") or "").strip(), password=password,
                               ssl=bool(form.get("ssl")))
        if not cfg.user:
            raise LawhError("اكتب اسم المستخدم.")
        return cfg, profile

    @endpoint
    def test_connection(self, form: dict) -> dict:
        cfg, _ = self._config(form)
        with Session(cfg) as s:
            return {"encrypted": s.is_encrypted(), "server": _server_version(s)}

    @endpoint
    def connect(self, form: dict) -> dict:
        cfg, profile = self._config(form)
        session = Session(cfg).connect()
        if self._session is not None:
            self._session.close()
        self._session, self._tables = session, {}
        self._label = (form.get("name") or "").strip() or f"{cfg.user}@{cfg.host}"
        profile_id = None
        if form.get("remember"):
            p = profile or Profile(name="")
            p.name = (form.get("name") or "").strip() or f"{cfg.user}@{cfg.host}"
            p.host, p.port, p.user, p.ssl = cfg.host, cfg.port, cfg.user, cfg.ssl
            self._profiles.save(p, password=form.get("password") or None)
            profile_id = p.id
        elif profile is not None:
            profile_id = profile.id
        self._profile_id = profile_id
        dbs = list_databases(session)
        # a close-time automatic backup was skipped or failed last time: run it now (the UI starts it)
        pending = backup_paths.is_pending(profile_id)
        auto_pending = pending and bool(backup_paths.due_databases(self._label, profile_id, dbs))
        if pending and not auto_pending:
            backup_paths.set_pending(profile_id, False)  # a backup was made meanwhile
        return {"databases": dbs, "encrypted": session.is_encrypted(),
                "server": _server_version(session), "profile_id": profile_id,
                "label": (form.get("name") or "").strip() or f"{cfg.user}@{cfg.host}",
                "last_database": profile.last_database if profile else None, "auto_pending": auto_pending}

    @endpoint
    def disconnect(self) -> None:
        if self._session is not None:
            self._session.close()
        self._session, self._tables = None, {}

    # ------------------------------------------------------------------ browsing
    @endpoint
    def list_databases(self) -> list[str]:
        return list_databases(self._s())

    @endpoint
    def list_tables(self, db: str) -> list[dict]:
        return [{"name": t.name, "is_view": t.is_view} for t in list_tables(self._s(), db)]

    @endpoint
    def remember_database(self, profile_id: str | None, db: str) -> None:
        if profile_id:
            p = self._profiles.get(profile_id)
            p.last_database = db
            self._profiles.save(p)

    @endpoint
    def open_table(self, db: str, table: str) -> dict:
        info = self._table(db, table, refresh=True)
        reason = None
        if info.is_view:
            reason = "هذا «عرض» (View) وليس جدولاً، لذلك يُعرض للقراءة فقط."
        elif not info.primary_key:
            reason = ("هذا الجدول ليس له مفتاح أساسي، لذلك يُعرض للقراءة فقط "
                      "حتى لا يُعدَّل أو يُحذف صف غير الذي تقصده.")
        return {
            "database": db, "table": table, "editable": info.editable, "readonly_reason": reason,
            "primary_key": list(info.primary_key),
            "columns": [{"field": _field(i), "name": c.name, "type": c.column_type, "kind": kind_label(c),
                         "nullable": c.nullable, "pk": c.name in info.primary_key,
                         "auto_increment": c.auto_increment, "max_length": c.max_length}
                        for i, c in enumerate(info.columns)],
        }

    @endpoint
    def fetch_page(self, req: dict) -> dict:
        info = self._table(req["db"], req["table"])
        names = info.column_names
        by_field = {_field(i): n for i, n in enumerate(names)}
        filters = {by_field[f["field"]]: str(f.get("value") or "")
                   for f in req.get("filters") or [] if f.get("field") in by_field}
        sort = (req.get("sort") or [None])[0]
        page = fetch_page(self._s(), info, PageRequest(
            page=int(req.get("page") or 1), page_size=int(req.get("size") or 100),
            search=req.get("search") or "", filters=filters,
            sort_column=by_field.get(sort["field"]) if sort else None,
            sort_desc=bool(sort and sort.get("dir") == "desc"),
        ))
        pk_idx = [names.index(k) for k in info.primary_key]
        data = []
        for r, row in enumerate(page.rows):
            item = {_field(i): to_json(v) for i, v in enumerate(row)}
            item["__rid"] = f"p{page.page}-{r}"
            if info.editable:
                item["__key"] = {names[i]: to_json(row[i]) for i in pk_idx}
            data.append(item)
        return {"data": data, "last_page": page.page_count, "last_row": page.total, "page": page.page}

    @endpoint
    def save_changes(self, req: dict) -> dict:
        info = self._table(req["db"], req["table"])
        cols = {c.name: c for c in info.columns}

        def key(k: dict) -> dict:
            return {n: key_from_json(info.column(n), v) for n, v in k.items()}

        def values(vals: dict) -> dict:
            out = {}
            for n, v in vals.items():
                if n not in cols:
                    raise LawhError(f"العمود «{n}» غير موجود في الجدول.")
                out[n] = value_from_ui(cols[n], v)
            return out

        changes = ChangeSet(
            updates=[RowUpdate(key(u["key"]), values(u["values"])) for u in req.get("updates") or []],
            inserts=[{n: value_from_ui(cols[n], v) for n, v in row.items() if n in cols and v not in ("", None)}
                     for row in req.get("inserts") or []],
            deletes=[key(k) for k in req.get("deletes") or []],
        )
        r = apply_changes(self._s(), info, changes)
        return {"updated": r.updated, "inserted": r.inserted, "deleted": r.deleted}

    # ------------------------------------------------------------------ SQL
    @endpoint
    def current_database(self) -> str | None:
        return self._s().database

    @endpoint
    def use_database(self, db: str) -> None:
        self._s().use_database(db)

    @endpoint
    def run_sql(self, sql: str, confirmed: bool = False) -> dict:
        results = run_sql(self._s(), sql, confirmed=bool(confirmed))
        self._tables = {}  # structure may have changed
        return {
            "database": self._s().database,
            "results": [{"sql": r.sql, "is_query": r.is_query, "columns": r.columns,
                         "rows": [[to_json(v) for v in row] for row in r.rows],
                         "affected": r.affected, "truncated": r.truncated, "elapsed_ms": r.elapsed_ms}
                        for r in results],
        }

    # ------------------------------------------------------------------ files
    @endpoint
    def pick_open_file(self) -> str | None:
        import webview
        paths = self._window.create_file_dialog(webview.FileDialog.OPEN,
                                                file_types=("ملفات Excel (*.xlsx;*.xlsm)",))
        return paths[0] if paths else None

    @endpoint
    def pick_save_file(self, name: str, fmt: str) -> str | None:
        import webview
        types = ("ملف Excel (*.xlsx)",) if fmt == "xlsx" else ("ملف CSV (*.csv)",)
        path = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name, file_types=types)
        if not path:
            return None
        path = path if isinstance(path, str) else path[0]
        if not path.lower().endswith("." + fmt):
            path += "." + fmt
        return path

    # ------------------------------------------------------------------ import
    @endpoint
    def import_preview(self, path: str, sheet: str | None, db: str | None, table: str | None) -> dict:
        p = preview(path, sheet or None)
        self._previews[(path, p.sheet)] = p
        out: dict[str, Any] = {
            "path": path, "file_name": Path(path).name, "sheet": p.sheet, "sheet_names": p.sheet_names,
            "headers": p.headers, "total_rows": p.total_rows,
            "sample": [[to_json(v) for v in row] for row in p.sample],
            "kinds": [FILE_KIND_LABELS[k] for k in p.kinds()], "sql_types": p.sql_types(),
        }
        if db:
            out["new_table_name"] = suggest_table_name(self._s(), db, Path(path).stem.replace(" ", "_"))
        if db and table:
            info = self._table(db, table, refresh=True)
            out["target_columns"] = [{"name": c.name, "kind": kind_label(c),
                                      "required": not c.nullable and c.default is None and not c.auto_increment}
                                     for c in info.columns]
            out["mapping"] = suggest_mapping(p.headers, info)
        return out

    @endpoint
    def import_run(self, req: dict) -> dict:
        p = self._previews.get((req["path"], req["sheet"]))
        if p is None:
            p = preview(req["path"], req["sheet"])
        plan = ImportPlan(p, req["mode"], req["db"], req["table"], dict(req.get("mapping") or {}),
                          add_id_column=bool(req.get("add_id", True)))
        if not self._transfer_lock.acquire(blocking=False):
            raise LawhError("توجد عملية استيراد أو تصدير جارية. انتظر حتى تنتهي.")
        try:
            with self._s().clone() as s:
                r = run_import(s, plan, on_progress=lambda d, t: self._emit("progress", {"done": d, "total": t}))
        finally:
            self._transfer_lock.release()
        self._tables.pop((req["db"], req["table"]), None)
        return {"table": r.table, "inserted": r.inserted, "created_table": r.created_table,
                "id_column": r.id_column}

    # ------------------------------------------------------------------ export
    @endpoint
    def export_run(self, req: dict) -> dict:
        info = self._table(req["db"], req["table"])
        by_field = {_field(i): n for i, n in enumerate(info.column_names)}
        filters = {by_field[f["field"]]: str(f.get("value") or "")
                   for f in req.get("filters") or [] if f.get("field") in by_field}
        sort = (req.get("sort") or [None])[0]
        if not self._transfer_lock.acquire(blocking=False):
            raise LawhError("توجد عملية استيراد أو تصدير جارية. انتظر حتى تنتهي.")
        try:
            with self._s().clone() as s:
                r = export_table(s, info, req["path"], fmt=req["fmt"], scope=req["scope"],
                                 search=req.get("search") or "", filters=filters,
                                 sort_column=by_field.get(sort["field"]) if sort else None,
                                 sort_desc=bool(sort and sort.get("dir") == "desc"),
                                 on_progress=lambda d, t: self._emit("progress", {"done": d, "total": t}))
        finally:
            self._transfer_lock.release()
        return {"path": r.path, "rows": r.rows}

    # ------------------------------------------------------------------ database menu (backup, restore, ...)
    def _run_job(self, kind: str, fn: Callable[[Session], Any]) -> Any:
        """One long job at a time, on its own connection so browsing stays responsive; cancellable."""
        if not self._transfer_lock.acquire(blocking=False):
            raise LawhError("توجد عملية أخرى جارية (نسخ أو استرجاع أو استيراد أو تصدير). انتظر حتى تنتهي.")
        self._cancel.clear()
        if kind == "auto" and self._skip_close:  # «skip» was pressed before this backup even started
            self._cancel.set()
        self._job = kind
        try:
            with self._s().clone() as s:
                return fn(s)
        finally:
            self._job = None
            self._transfer_lock.release()

    def job_running(self) -> str | None:
        return self._job

    def cancel_running_job(self) -> None:
        self._cancel.set()

    @endpoint
    def cancel_job(self) -> None:
        self._cancel.set()

    @endpoint
    def backup_target(self, db: str) -> dict:
        path = backup_paths.new_backup_path(self._label, db)
        return {"path": str(path), "folder": str(path.parent)}

    @endpoint
    def pick_backup_save(self, db: str) -> str | None:
        import webview
        default = backup_paths.new_backup_path(self._label, db)
        folder = default.parent if default.parent.exists() else backup_paths.backup_root()
        path = self._window.create_file_dialog(webview.FileDialog.SAVE, directory=str(folder if folder.exists() else ""),
                                               save_filename=default.name, file_types=("ملف SQL (*.sql)",))
        if not path:
            return None
        path = path if isinstance(path, str) else path[0]
        return path if path.lower().endswith(".sql") else path + ".sql"

    @endpoint
    def backup_run(self, req: dict) -> dict:
        db, path = req["db"], req["path"]

        def progress(phase, name, i, n, rows):
            self._emit("job", {"kind": "backup", "phase": phase, "name": name, "index": i, "count": n, "rows": rows})

        r = self._run_job("backup", lambda s: dump_database(s, db, path, on_progress=progress, cancel=self._cancel))
        return {"path": r.path, "folder": str(Path(r.path).parent), "size": r.size, "tables": r.tables,
                "rows": r.rows, "views": r.views, "triggers": r.triggers, "routines": r.routines,
                "events": r.events, "skipped": r.skipped, "hidden": r.hidden}

    @endpoint
    def pick_backup_open(self, db: str | None = None) -> str | None:
        import webview
        folder = backup_paths.db_folder(self._label, db) if db else backup_paths.backup_root()
        if not folder.exists():
            folder = backup_paths.backup_root()
        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, directory=str(folder if folder.exists() else ""),
                                                file_types=("ملفات SQL (*.sql)", "كل الملفات (*.*)"))
        return paths[0] if paths else None

    @endpoint
    def restore_inspect(self, path: str, db: str | None = None) -> dict:
        info = inspect_file(path)
        base = info.database or db or Path(path).stem
        return {"path": info.path, "file_name": Path(path).name, "size": info.size, "source": info.source,
                "complete": info.complete, "database": info.database, "created": info.created,
                "multi": info.multi, "suggested": suggest_name(self._s(), base)}

    @endpoint
    def restore_run(self, req: dict) -> dict:
        def progress(done, total, table):
            self._emit("job", {"kind": "restore", "done": done, "total": total, "name": table})

        r = self._run_job("restore", lambda s: restore_file(s, req["path"], req["name"], on_progress=progress,
                                                            cancel=self._cancel))
        return {"database": r.database, "tables": r.tables, "rows": r.rows, "warnings": r.warnings,
                "skipped": r.skipped}

    @endpoint
    def export_db_run(self, req: dict) -> dict:
        db = req["db"]

        def progress(name, i, n, rows):
            self._emit("job", {"kind": "export", "name": name, "index": i, "count": n, "rows": rows})

        r = self._run_job("export", lambda s: export_database(s, db, req["path"], on_progress=progress,
                                                               cancel=self._cancel))
        return {"path": r.path, "tables": r.tables, "rows": r.rows, "sheets": r.sheets}

    @endpoint
    def db_info(self, db: str) -> dict:
        return database_info(self._s(), db)

    @endpoint
    def count_rows(self, db: str, table: str) -> int:
        return count_rows(self._s(), db, table)

    # ------------------------------------------------------------------ backup all, history, settings, automatic
    @endpoint
    def backup_all_target(self) -> dict:
        return {"folder": str(backup_paths.new_all_folder(self._label)), "databases": list_databases(self._s())}

    @endpoint
    def backup_all_run(self, req: dict) -> dict:
        dbs = [d for d in req.get("dbs") or [] if isinstance(d, str)]
        if not dbs:
            raise LawhError("اختر قاعدة بيانات واحدة على الأقل.")
        folder = backup_paths.new_all_folder(self._label)

        def work(s: Session) -> dict:
            items, failed = [], []
            try:
                for n, db in enumerate(dbs, 1):
                    def progress(phase, name, i, count, rows, db=db, n=n):
                        self._emit("job", {"kind": "all", "db": db, "db_index": n, "db_count": len(dbs),
                                           "phase": phase, "name": name, "index": i, "count": count, "rows": rows})
                    progress("start", "", 0, 0, 0)
                    try:
                        r = dump_database(s, db, folder / f"{backup_paths.safe_folder(db)}.sql",
                                          on_progress=progress, cancel=self._cancel, kind="all")
                        items.append({"db": db, "size": r.size, "tables": r.tables, "rows": r.rows,
                                      "skipped": r.skipped, "hidden": r.hidden})
                    except Cancelled:
                        raise
                    except LawhError as err:  # e.g. no access to this database: note it and go on
                        failed.append({"db": db, "message": err.message})
            except Cancelled:
                shutil.rmtree(folder, ignore_errors=True)  # a cancelled set is not kept, even its finished files
                raise LawhError("أُلغيت النسخة، ولم يُحفظ أي ملف.") from None
            return {"folder": str(folder), "items": items, "failed": failed,
                    "size": sum(i["size"] for i in items)}

        return self._run_job("all", work)

    @endpoint
    def list_backups(self, db: str | None = None) -> dict:
        items = backup_paths.list_backups(self._label, db or None)
        return {"root": str(backup_paths.backup_root()),
                "folder": str(backup_paths.connection_folder(self._label)),
                "items": [b.to_dict() for b in items]}

    @endpoint
    def delete_backup(self, path: str) -> None:
        p = Path(path)
        if p.suffix.lower() != ".sql" or not backup_paths.inside_root(p):
            raise LawhError("لا يمكن حذف هذا الملف من هنا.")
        p.unlink(missing_ok=True)
        try:  # an emptied «backup all» folder goes too
            if p.parent.parent.name == backup_paths.ALL_FOLDER and not any(p.parent.iterdir()):
                p.parent.rmdir()
        except OSError:
            pass

    @endpoint
    def open_backup_folder(self, path: str | None = None) -> None:
        folder = Path(path) if path else backup_paths.backup_root()
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)  # type: ignore[attr-defined]

    @endpoint
    def backup_settings(self) -> dict:
        root, default = backup_paths.backup_root(), backup_paths.default_root()
        return {"folder": str(root), "default_folder": str(default), "is_default": root == default,
                "keep": backup_paths.keep_count(), "profile_saved": bool(self._profile_id),
                "auto": backup_paths.auto_config(self._profile_id), "databases": list_databases(self._s()),
                "connection": self._label}

    @endpoint
    def save_backup_settings(self, req: dict) -> dict:
        try:
            keep = int(req.get("keep") or backup_paths.DEFAULT_KEEP)
        except (TypeError, ValueError):
            raise LawhError("عدد النسخ التلقائية المحفوظة يجب أن يكون رقماً.") from None
        if not 1 <= keep <= 999:
            raise LawhError("عدد النسخ التلقائية المحفوظة يجب أن يكون بين 1 و 999.")
        folder = (req.get("folder") or "").strip()
        default = str(backup_paths.default_root())
        backup_paths.update_settings(auto_keep=keep, backup_dir=folder if folder and folder != default else None)
        auto = req.get("auto")
        if auto is not None:
            if not self._profile_id:
                raise LawhError("احفظ هذا الاتصال أولاً (علّم «تذكّر هذا الاتصال» عند الاتصال) لتفعيل النسخ التلقائية.")
            backup_paths.set_auto_config(self._profile_id, list(auto.get("dbs") or []), auto.get("every") or "daily")
        return self.backup_settings()["data"]

    @endpoint
    def pick_folder(self) -> str | None:
        import webview
        start = backup_paths.backup_root()
        paths = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=str(start if start.exists() else ""))
        return (paths if isinstance(paths, str) else paths[0]) if paths else None

    def due_backups(self) -> list[str]:
        """Databases whose automatic backup is due now (empty when not connected / not set up)."""
        if self._session is None or not self._session.connected or not self._profile_id:
            return []
        try:
            return backup_paths.due_databases(self._label, self._profile_id, list_databases(self._session))
        except Exception:
            log.warning("could not check automatic backups", exc_info=True)
            return []

    @endpoint
    def auto_due(self) -> list[str]:
        return self.due_backups()

    @endpoint
    def auto_backup_run(self) -> dict:
        """Back up every due database (kind "auto"), then keep only the newest N automatic copies of each.
        A cancelled or failed run is remembered and retried right after the next connect."""
        due = self.due_backups()
        if not due:
            backup_paths.set_pending(self._profile_id, False)
            return {"done": [], "failed": [], "cancelled": False}

        def work(s: Session) -> dict:
            done, failed = [], []
            for n, db in enumerate(due, 1):
                def progress(phase, name, i, count, rows, db=db, n=n):
                    self._emit("job", {"kind": "auto", "db": db, "db_index": n, "db_count": len(due),
                                       "phase": phase, "name": name, "index": i, "count": count, "rows": rows})
                progress("start", "", 0, 0, 0)
                try:
                    r = dump_database(s, db, backup_paths.new_backup_path(self._label, db),
                                      on_progress=progress, cancel=self._cancel, kind="auto")
                    backup_paths.prune_auto(self._label, db)
                    done.append({"db": db, "path": r.path, "size": r.size})
                except Cancelled:
                    return {"done": done, "failed": failed, "cancelled": True}
                except LawhError as err:
                    failed.append({"db": db, "message": err.message})
            return {"done": done, "failed": failed, "cancelled": False}

        try:
            r = self._run_job("auto", work)
        except LawhError:
            backup_paths.set_pending(self._profile_id, True)
            raise
        backup_paths.set_pending(self._profile_id, bool(r["cancelled"] or r["failed"]))
        log.info("auto backup done=%d failed=%d cancelled=%s", len(r["done"]), len(r["failed"]), r["cancelled"])
        return r

    @endpoint
    def skip_auto_backup(self) -> None:
        backup_paths.set_pending(self._profile_id, True)

    @endpoint
    def skip_close_backup(self) -> None:
        """«Skip this time and close»: stop the close-time backup now or before it starts."""
        self._skip_close = True
        self._cancel.set()

    @endpoint
    def finish_close(self) -> None:
        """Called by the close-time backup dialog when it is done or skipped: close the window for real."""
        self._closing_ok = True
        if self._window is not None:
            threading.Thread(target=self._window.destroy, daemon=True).start()


def _server_version(s: Session) -> str:
    with s.cursor() as cur:
        cur.execute("SELECT VERSION()")
        return cur.fetchone()[0]
