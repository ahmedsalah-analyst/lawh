"""Back up one database to a plain .sql file, in pure Python (no mysqldump needed).

What goes in: every table (structure with keys, foreign keys, indexes, defaults and the
AUTO_INCREMENT counter, then the rows), views (ordered so a view comes after the views it
reads), triggers (after the rows, so they do not fire while restoring), and stored
procedures, functions and events when the user may read them; when not, they are listed
in ``skipped`` and the backup continues.

* One consistent snapshot (InnoDB): rows added while the backup runs are not half-included.
* The file has no ``USE`` / ``CREATE DATABASE`` / ``DROP`` statements, so running it can
  only add objects to whichever database it is restored into, never drop anything.
* DEFINER clauses are removed (restoring would otherwise need SUPER on another server),
  and views lose their ``\\`db\\`.`` prefixes so they point at the restored copy.
* The last line is a completion marker; a file without it is incomplete.
* Written to ``<name>.part`` and renamed at the end; a cancelled/failed backup leaves no file.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from pymysql.converters import escape_string
from pymysql.cursors import SSCursor

from .. import __version__
from ..db.session import Session
from ..errors import LawhError, translate
from ..sql_text import quote_ident

log = logging.getLogger("lawh.backup")

HEADER_FIRST_LINE = "-- Lawh backup"
COMPLETE_MARKER = "-- Lawh backup complete"
INSERT_BYTES = 1_000_000  # one INSERT statement holds rows up to about this size
_GENERATED = re.compile(r"\b(VIRTUAL|STORED|PERSISTENT) GENERATED\b", re.IGNORECASE)
DEFINER_RE = re.compile(r"\s*DEFINER\s*=\s*(?:`(?:[^`]|``)*`|'(?:[^']|'')*'|[^\s@]+)\s*@\s*"
                        r"(?:`(?:[^`]|``)*`|'(?:[^']|'')*'|[^\s*]+)", re.IGNORECASE)

# Called with (phase, current_name, index, count, rows_done)
Progress = Callable[[str, str, int, int, int], None]


class Cancelled(LawhError):
    def __init__(self):
        super().__init__("أُلغيت العملية. لم يُحفظ أي ملف.")


@dataclass
class DumpResult:
    path: str
    size: int
    tables: int = 0
    rows: int = 0
    views: int = 0
    triggers: int = 0
    routines: int = 0
    events: int = 0
    skipped: list[str] = field(default_factory=list)  # objects seen but not readable by this user
    hidden: list[str] = field(default_factory=list)  # kinds MySQL hides entirely from this user


def literal(v: Any) -> str:
    """A Python value from PyMySQL as a SQL literal."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex() if v else "''"
    if isinstance(v, dt.datetime):
        return "'" + v.isoformat(sep=" ") + "'"
    if isinstance(v, dt.date):
        return "'" + v.isoformat() + "'"
    if isinstance(v, dt.time):
        return "'" + v.isoformat() + "'"
    if isinstance(v, dt.timedelta):  # MySQL TIME, may be negative or > 24h
        total = v.days * 86400 * 1_000_000 + v.seconds * 1_000_000 + v.microseconds
        sign, total = ("-", -total) if total < 0 else ("", total)
        secs, micro = divmod(total, 1_000_000)
        text = f"{sign}{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"
        return "'" + text + (f".{micro:06d}" if micro else "") + "'"
    if isinstance(v, (set, frozenset)):  # MySQL SET
        return "'" + escape_string(",".join(sorted(v))) + "'"
    return "'" + escape_string(str(v)) + "'"


def strip_definer(sql: str) -> str:
    return DEFINER_RE.sub("", sql, count=1)


def _unqualify(sql: str, db: str) -> str:
    return sql.replace(quote_ident(db) + ".", "")


def _order_views(defs: dict[str, str]) -> list[str]:
    """Views that read other views come after them (simple dependency sort by name mention)."""
    names = sorted(defs)
    deps = {n: {m for m in names if m != n and quote_ident(m) in defs[n]} for n in names}
    out: list[str] = []
    placed: set[str] = set()
    while len(out) < len(names):
        ready = [n for n in names if n not in placed and deps[n] <= placed]
        if not ready:  # a cycle cannot exist in MySQL; just keep the remaining order
            ready = [n for n in names if n not in placed]
        for n in ready:
            out.append(n)
            placed.add(n)
    return out


def dump_database(session: Session, db: str, path: str | Path, *,
                  on_progress: Progress | None = None,
                  cancel: threading.Event | None = None,
                  kind: str = "manual") -> DumpResult:
    """``session`` should be a dedicated connection (it is left inside a read transaction until done).
    ``kind`` ("manual" | "auto" | "all") goes into the header; the history and the clean-up read it."""
    target = Path(path)
    tmp = target.with_name(target.name + ".part")
    res = DumpResult(path=str(target), size=0)
    q = quote_ident(db)

    def check_cancel():
        if cancel is not None and cancel.is_set():
            raise Cancelled()

    def progress(phase, name, i, n):
        if on_progress:
            on_progress(phase, name, i, n, res.rows)

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with session.cursor() as cur:
            cur.execute("SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME "
                        "FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = %s", (db,))
            row = cur.fetchone()
            if row is None:
                raise LawhError(f"قاعدة البيانات «{db}» غير موجودة. ربما حُذفت أو تغيّر اسمها.", code=1049)
            charset, collation = row
            cur.execute("SELECT VERSION()")
            server = cur.fetchone()[0]
            cur.execute("SET SESSION time_zone = '+00:00'")  # TIMESTAMP values move between servers unchanged
            cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            cur.execute("SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
                        "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME", (db,))
            objects = cur.fetchall()
        res.hidden = _maybe_hidden(session, db)
        tables = [n for n, t in objects if t == "BASE TABLE"]
        views = [n for n, t in objects if t != "BASE TABLE"]

        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            now = dt.datetime.now().replace(microsecond=0)
            f.write(f"{HEADER_FIRST_LINE}\n"
                    f"-- Database: {db}\n"
                    f"-- Server: MySQL {server}\n"
                    f"-- Created: {now.isoformat(sep=' ')}\n"
                    f"-- Lawh version: {__version__}\n"
                    f"-- Charset: {charset} {collation}\n"
                    f"-- Kind: {kind}\n"
                    "-- This file restores into the database it is run in; it never creates or drops a database.\n\n"
                    "SET NAMES utf8mb4;\n"
                    "SET FOREIGN_KEY_CHECKS = 0;\n"
                    "SET UNIQUE_CHECKS = 0;\n"
                    "SET SQL_MODE = 'NO_AUTO_VALUE_ON_ZERO';\n"
                    "SET time_zone = '+00:00';\n\n")

            # ---- tables and rows
            for i, t in enumerate(tables, 1):
                check_cancel()
                progress("table", t, i, len(tables))
                with session.cursor() as cur:
                    cur.execute(f"SHOW CREATE TABLE {q}.{quote_ident(t)}")
                    create = cur.fetchone()[1]
                    cur.execute("SELECT COLUMN_NAME, EXTRA FROM information_schema.COLUMNS "
                                "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION", (db, t))
                    cols = [name for name, extra in cur.fetchall() if not _GENERATED.search(extra or "")]
                f.write(f"--\n-- Table {t}\n--\n{create};\n\n")
                res.tables += 1
                if not cols:
                    continue
                col_list = ", ".join(quote_ident(c) for c in cols)
                head = f"INSERT INTO {quote_ident(t)} ({col_list}) VALUES\n"
                with session.cursor(SSCursor) as cur:
                    cur.execute(f"SELECT {col_list} FROM {q}.{quote_ident(t)}")
                    batch: list[str] = []
                    size = 0
                    while rows := cur.fetchmany(1000):
                        check_cancel()
                        for r in rows:
                            text = "(" + ",".join(literal(v) for v in r) + ")"
                            batch.append(text)
                            size += len(text) + 2
                            if size >= INSERT_BYTES:
                                f.write(head + ",\n".join(batch) + ";\n")
                                batch, size = [], 0
                        res.rows += len(rows)
                        progress("table", t, i, len(tables))
                    if batch:
                        f.write(head + ",\n".join(batch) + ";\n")
                f.write("\n")

            # ---- views
            if views:
                defs = {}
                with session.cursor() as cur:
                    for v in views:
                        cur.execute(f"SHOW CREATE VIEW {q}.{quote_ident(v)}")
                        defs[v] = _unqualify(strip_definer(cur.fetchone()[1]), db)
                for i, v in enumerate(_order_views(defs), 1):
                    check_cancel()
                    progress("view", v, i, len(views))
                    f.write(f"--\n-- View {v}\n--\n{defs[v]};\n\n")
                    res.views += 1

            # ---- triggers, routines, events (need DELIMITER because their bodies contain ;)
            extra: list[tuple[str, str, str]] = []  # (kind, CREATE text, sql_mode it was written under)
            with session.cursor() as cur:
                cur.execute("SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = %s "
                            "ORDER BY EVENT_OBJECT_TABLE, ACTION_ORDER", (db,))
                triggers = [r[0] for r in cur.fetchall()]
                cur.execute("SELECT ROUTINE_NAME, ROUTINE_TYPE FROM information_schema.ROUTINES "
                            "WHERE ROUTINE_SCHEMA = %s ORDER BY ROUTINE_TYPE, ROUTINE_NAME", (db,))
                routines = cur.fetchall()
            for name in triggers:
                sql, mode = _show_create(session, f"SHOW CREATE TRIGGER {q}.{quote_ident(name)}", 2)
                if sql is None:
                    res.skipped.append(f"Trigger «{name}»")
                else:
                    extra.append(("trigger", strip_definer(sql), mode))
            for name, kind in routines:
                word = "PROCEDURE" if kind == "PROCEDURE" else "FUNCTION"
                sql, mode = _show_create(session, f"SHOW CREATE {word} {q}.{quote_ident(name)}", 2)
                if sql is None:
                    res.skipped.append(f"{'إجراء مخزّن' if word == 'PROCEDURE' else 'دالة'} «{name}»")
                else:
                    extra.append(("routine", strip_definer(sql), mode))
            for name in _list_events(session, db, res):
                sql, mode = _show_create(session, f"SHOW CREATE EVENT {q}.{quote_ident(name)}", 3)
                if sql is None:
                    res.skipped.append(f"حدث مجدول «{name}»")
                else:
                    extra.append(("event", strip_definer(sql), mode))
            if extra:
                f.write("DELIMITER ;;\n")
                for kind, sql, mode in extra:
                    check_cancel()
                    # each object is created under the SQL mode it was written with (e.g. ANSI_QUOTES)
                    f.write(f"SET SESSION SQL_MODE = {literal(mode)} ;;\n{sql} ;;\n")
                    if kind == "trigger":
                        res.triggers += 1
                    elif kind == "routine":
                        res.routines += 1
                    else:
                        res.events += 1
                f.write("SET SESSION SQL_MODE = 'NO_AUTO_VALUE_ON_ZERO' ;;\nDELIMITER ;\n\n")

            f.write("SET FOREIGN_KEY_CHECKS = 1;\nSET UNIQUE_CHECKS = 1;\n\n")
            f.write(f"{COMPLETE_MARKER}: {res.tables} tables, {res.rows} rows, {res.views} views, "
                    f"{res.triggers} triggers, {res.routines} routines, {res.events} events, "
                    f"{dt.datetime.now().replace(microsecond=0).isoformat(sep=' ')}\n")
        with session.cursor() as cur:
            cur.execute("COMMIT")
        os.replace(tmp, target)
    except BaseException as exc:
        _end_snapshot(session)  # an open read transaction would keep the tables locked against DROP/ALTER
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        if isinstance(exc, Exception) and not isinstance(exc, LawhError):
            raise translate(exc) from exc
        raise
    res.size = target.stat().st_size
    log.info("backup tables=%d rows=%d views=%d triggers=%d routines=%d events=%d skipped=%d bytes=%d",
             res.tables, res.rows, res.views, res.triggers, res.routines, res.events, len(res.skipped), res.size)
    return res


def _maybe_hidden(session: Session, db: str) -> list[str]:
    """MySQL does not even list triggers, routines or events to a user without the right
    privilege, so a backup would silently miss them. Report each kind the user may not see.
    Grants given through roles are not visible here, so this can warn when nothing is missing."""
    try:
        with session.cursor() as cur:
            cur.execute("SELECT PRIVILEGE_TYPE FROM information_schema.USER_PRIVILEGES")
            server_wide = {r[0].upper() for r in cur.fetchall()}
            cur.execute("SELECT TABLE_SCHEMA, PRIVILEGE_TYPE FROM information_schema.SCHEMA_PRIVILEGES")
            on_db = set()
            for pattern, priv in cur.fetchall():  # grants may use wildcards such as `shop%`
                cur.execute("SELECT %s LIKE %s", (db, pattern))
                if cur.fetchone()[0]:
                    on_db.add(priv.upper())
    except LawhError:
        return []
    either = server_wide | on_db
    out = []
    if "TRIGGER" not in either:
        out.append("Triggers")
    # routines are listed with SHOW_ROUTINE or server-wide SELECT, or ALTER ROUTINE / EXECUTE on the database
    if not server_wide & {"SELECT", "SHOW_ROUTINE"} and not on_db & {"ALTER ROUTINE", "EXECUTE"}:
        out.append("الإجراءات المخزّنة والدوال")
    if "EVENT" not in either:
        out.append("الأحداث المجدولة (Events)")
    return out


def _end_snapshot(session: Session) -> None:
    """End the read transaction (the streaming cursor was already drained when its block exited)."""
    try:
        with session.cursor() as cur:
            cur.execute("ROLLBACK")
    except Exception:
        pass


def _show_create(session: Session, sql: str, col: int) -> tuple[str | None, str]:
    """(CREATE text, sql_mode). The text is None when the user may not read it
    (the column comes back NULL, or access is denied)."""
    try:
        with session.cursor() as cur:
            cur.execute(sql)
            row = cur.fetchone()
    except LawhError as err:
        if err.code in (1044, 1142, 1227, 1370, 1449):
            return None, ""
        raise
    if not row or len(row) <= col or not row[col]:
        return None, ""
    return row[col], row[1] or ""


def _list_events(session: Session, db: str, res: DumpResult) -> list[str]:
    try:
        with session.cursor() as cur:
            cur.execute("SELECT EVENT_NAME FROM information_schema.EVENTS WHERE EVENT_SCHEMA = %s "
                        "ORDER BY EVENT_NAME", (db,))
            return [r[0] for r in cur.fetchall()]
    except LawhError as err:
        if err.code in (1044, 1142, 1227):
            res.skipped.append("الأحداث المجدولة (Events)")
            return []
        raise
