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
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from .. import __version__
from ..db import ConnectionConfig, Session
from ..db.browse import PageRequest, fetch_page
from ..db.edit import ChangeSet, RowUpdate, apply_changes
from ..db.schema import TableInfo, describe_table, list_databases, list_tables
from ..db.sql_runner import run_sql
from ..errors import LawhError, translate
from ..paths import logs_dir
from ..profiles import Profile, ProfileStore
from ..transfer.excel_reader import KIND_LABELS as FILE_KIND_LABELS
from ..transfer.excel_reader import FilePreview, preview
from ..transfer.exporter import export_table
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
        profile_id = None
        if form.get("remember"):
            p = profile or Profile(name="")
            p.name = (form.get("name") or "").strip() or f"{cfg.user}@{cfg.host}"
            p.host, p.port, p.user, p.ssl = cfg.host, cfg.port, cfg.user, cfg.ssl
            self._profiles.save(p, password=form.get("password") or None)
            profile_id = p.id
        elif profile is not None:
            profile_id = profile.id
        return {"databases": list_databases(session), "encrypted": session.is_encrypted(),
                "server": _server_version(session), "profile_id": profile_id,
                "label": (form.get("name") or "").strip() or f"{cfg.user}@{cfg.host}",
                "last_database": profile.last_database if profile else None}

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


def _server_version(s: Session) -> str:
    with s.cursor() as cur:
        cur.execute("SELECT VERSION()")
        return cur.fetchone()[0]
