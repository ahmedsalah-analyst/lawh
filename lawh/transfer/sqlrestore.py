"""Restore a .sql backup into a NEW database, never over an existing one.

Accepts Lawh backups and plain .sql files from mysqldump, MySQL Workbench and phpMyAdmin.

Safety rules:
* The target name must not exist (compared case-insensitively). The database is created
  here; if the restore fails or is cancelled, that new database (and only it) is dropped.
* Statements that would switch to or touch a database by name are skipped:
  ``USE``, ``CREATE/ALTER/DROP DATABASE``. A file holding several databases is refused.
* ``LOCK TABLES`` and global/replication ``SET`` statements are skipped (they need extra
  privileges and are not needed for the data). DEFINER clauses are removed.
* The file is read line by line, so large files do not fill memory. Bytes that are not
  UTF-8 (raw BLOBs in mysqldump files, latin1 dumps after their SET NAMES) reach the server
  unchanged, exactly as the mysql command-line client sends them.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from ..db.session import Session
from ..errors import LawhError, translate
from ..sql_text import quote_ident
from .sqldump import COMPLETE_MARKER, HEADER_FIRST_LINE, Cancelled, strip_definer

log = logging.getLogger("lawh.restore")

NAME_MAX = 64
_BAD_NAME = re.compile(r"[/\\.`\x00-\x1f]")
_SPECIAL = re.compile(r"['\"`]|/\*|--(?=[ \t\r\n]|$)|#")
_COND_PREFIX = re.compile(r"^/\*!\d*\s*")
_WORDS = re.compile(r"[A-Za-z_@]+")
_INSERT_NAME = re.compile(r"^\s*(?:/\*!\d*\s*)?(?:INSERT|REPLACE)\s+(?:IGNORE\s+)?INTO\s+`((?:[^`]|``)+)`", re.I)
_CREATE_TABLE = re.compile(r"^\s*(?:/\*!\d*\s*)?CREATE\s+(?:TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`((?:[^`]|``)+)`",
                           re.I)
_USE_LINE = re.compile(rb"^\s*USE\s+`?((?:[^`;\s]|``)+)`?\s*;", re.I)
_CREATE_DB_LINE = re.compile(rb"^\s*CREATE\s+(?:DATABASE|SCHEMA)\b(?:\s*/\*!\d+\s*IF\s+NOT\s+EXISTS\s*\*/|\s+IF\s+NOT\s+EXISTS)?"
                             rb"\s*`?((?:[^`;\s]|``)+)`?(.*)", re.I)

# Notices about syntax a future MySQL will drop (utf8mb3, int(11), ...): not about the data, so not reported
DEPRECATION_WARNINGS = frozenset({1287, 1681, 3719, 3778, 1831, 3090})

# Called with (bytes_done, bytes_total, current_table)
Progress = Callable[[int, int, str], None]


# ---------------------------------------------------------------- reading statements
def iter_statements(lines: Iterator[str]) -> Iterator[tuple[str, int]]:
    """Split SQL text into statements: honours quotes, comments and the client-side
    ``DELIMITER`` command. Plain comments are dropped; ``/*! ... */`` ones are kept
    because MySQL executes them. Yields ``(statement, first_line_number)``."""
    delim = ";"
    buf: list[str] = []
    started = 0  # line of the first real text in buf
    quote = ""  # the open quote character, if any
    block = ""  # "" | "keep" | "drop": inside a /* */ comment
    line_no = 0

    def blank() -> bool:
        return not any(part.strip() for part in buf)

    for line in lines:
        line_no += 1
        if not quote and not block and blank():
            s = line.strip()
            if s[:10].upper().startswith("DELIMITER") and (len(s) == 9 or s[9] in " \t"):
                new = s[9:].strip()
                if new:
                    delim = new
                continue
        i, n = 0, len(line)
        while i < n:
            if block:
                j = line.find("*/", i)
                end = n if j == -1 else j + 2
                if block == "keep":
                    buf.append(line[i:end])
                if j == -1:
                    break
                i, block = end, ""
                continue
            if quote:
                j = i
                while True:
                    k = line.find(quote, j)
                    if quote != "`":
                        b = line.find("\\", j)
                        if b != -1 and (k == -1 or b < k):
                            j = b + 2
                            continue
                    if k == -1:
                        buf.append(line[i:])
                        i = n
                        break
                    if k + 1 < n and line[k + 1] == quote:  # doubled quote inside the literal
                        j = k + 2
                        continue
                    buf.append(line[i:k + 1])
                    i, quote = k + 1, ""
                    break
                continue
            m = _SPECIAL.search(line, i)
            d = line.find(delim, i)
            if d != -1 and (m is None or d < m.start()):
                if not started and line[i:d].strip():
                    started = line_no
                buf.append(line[i:d])
                text = "".join(buf).strip()
                if text:
                    yield text, started or line_no
                buf, started = [], 0
                i = d + len(delim)
                continue
            if m is None:
                if not started and line[i:].strip():
                    started = line_no
                buf.append(line[i:])
                break
            if not started and line[i:m.start()].strip():
                started = line_no
            buf.append(line[i:m.start()])
            tok = m.group()
            if tok in ("'", '"', "`"):
                if not started:
                    started = line_no
                quote = tok
                buf.append(tok)
                i = m.end()
            elif tok == "/*":
                if line.startswith("/*!", m.start()):
                    if not started:
                        started = line_no
                    block = "keep"
                    buf.append("/*")
                else:
                    block = "drop"
                i = m.end()
            else:  # -- or # : comment to the end of the line
                buf.append("\n")
                break
    text = "".join(buf).strip()
    if text:
        yield text, started or line_no


def _read_lines(path: Path, on_bytes: Callable[[int], None] | None = None) -> Iterator[str]:
    done = 0
    with open(path, "rb") as fb:
        for n, raw in enumerate(fb):
            done += len(raw)
            line = raw.decode("utf-8", "surrogateescape")  # PyMySQL re-encodes with surrogateescape
            if n == 0 and line.startswith("﻿"):
                line = line[1:]
            if on_bytes and n % 200 == 0:
                on_bytes(done)
            yield line
    if on_bytes:
        on_bytes(done)


def _words(sql: str) -> list[str]:
    s = _COND_PREFIX.sub("", sql.lstrip(), count=1)
    return [w.upper() for w in _WORDS.findall(s[:300])[:3]]


def classify(sql: str) -> str | None:
    """Why a statement is skipped, or None to run it."""
    w = _words(sql)
    if not w:
        return None
    head = w[0]
    if head == "USE":
        return "use"
    if head in ("CREATE", "DROP", "ALTER") and len(w) > 1 and w[1] in ("DATABASE", "SCHEMA"):
        return "database"
    if head in ("LOCK", "UNLOCK"):
        return "lock"
    if head == "SET":
        upper = sql[:400].upper()
        if "@@GLOBAL" in upper or "SQL_LOG_BIN" in upper or "GTID_PURGED" in upper:
            return "global"
    return None


# ---------------------------------------------------------------- inspecting a file
@dataclass
class FileInfo:
    path: str
    size: int
    source: str  # "lawh" | "mysqldump" | "phpmyadmin" | "other"
    complete: bool | None  # None: the file type has no completion marker, so it cannot be checked
    database: str | None = None  # the database the backup came from, when the file says
    created: str | None = None
    charset: str | None = None
    collation: str | None = None
    databases: list[str] = field(default_factory=list)  # names used by USE / CREATE DATABASE

    @property
    def multi(self) -> bool:
        return len({d.lower() for d in self.databases}) > 1


def inspect_file(path: str | Path) -> FileInfo:
    p = Path(path)
    if not p.exists():
        raise LawhError("الملف غير موجود. ربما نُقل أو حُذف.")
    size = p.stat().st_size
    if size == 0:
        raise LawhError("الملف فارغ، لا يحتوي على أي بيانات.")
    with open(p, "rb") as fb:
        head = fb.read(8192).decode("utf-8", errors="replace").lstrip("﻿")
        fb.seek(max(0, size - 4096))
        tail = fb.read().decode("utf-8", errors="replace")
    info = FileInfo(str(p), size, "other", None)
    if head.startswith(HEADER_FIRST_LINE):
        info.source = "lawh"
        info.complete = COMPLETE_MARKER in tail
        info.database = _header(head, "Database")
        info.created = _header(head, "Created")
        cs = (_header(head, "Charset") or "").split()
        if len(cs) == 2:
            info.charset, info.collation = cs
    elif "-- MySQL dump" in head or "-- MariaDB dump" in head:
        info.source = "mysqldump"
        info.complete = "-- Dump completed" in tail
        m = re.search(r"Database:\s*(\S+)", head)
        info.database = m.group(1) if m else None
        m = re.search(r"-- Dump completed on\s+(.+)", tail)
        info.created = m.group(1).strip() if m else None
    elif "phpMyAdmin SQL Dump" in head:
        info.source = "phpmyadmin"
        m = re.search(r"-- Database:\s*`?([^`\r\n]+)`?", head)
        info.database = m.group(1).strip() if m else None
        m = re.search(r"-- Generation Time:\s*(.+)", head)
        info.created = m.group(1).strip() if m else None
    with open(p, "rb") as fb:
        for raw in fb:
            if len(raw) > 2000 or not raw.lstrip()[:1].isalpha():
                continue
            m = _USE_LINE.match(raw)
            if m:
                info.databases.append(m.group(1).decode("utf-8", "replace").replace("``", "`"))
                continue
            m = _CREATE_DB_LINE.match(raw)
            if m:
                name = m.group(1).decode("utf-8", "replace").replace("``", "`")
                info.databases.append(name)
                rest = m.group(2).decode("utf-8", "replace")
                cs = re.search(r"CHARACTER SET\s+(\w+)", rest, re.I)
                co = re.search(r"COLLATE\s+(\w+)", rest, re.I)
                if cs and not info.charset:
                    info.charset = cs.group(1)
                if co and not info.collation:
                    info.collation = co.group(1)
    if info.database is None and info.databases:
        info.database = info.databases[0]
    return info


def _header(head: str, key: str) -> str | None:
    m = re.search(rf"^-- {key}: (.+)$", head, re.M)
    return m.group(1).strip() if m else None


# ---------------------------------------------------------------- names
def existing_databases(session: Session) -> set[str]:
    with session.cursor() as cur:
        cur.execute("SHOW DATABASES")
        return {r[0].lower() for r in cur.fetchall()}


def validate_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise LawhError("اكتب اسم قاعدة البيانات الجديدة.")
    if len(name) > NAME_MAX:
        raise LawhError(f"اسم قاعدة البيانات أطول من {NAME_MAX} حرفاً.")
    if _BAD_NAME.search(name):
        raise LawhError("اسم قاعدة البيانات لا يمكن أن يحتوي على / أو \\ أو نقطة أو علامة `.")
    return name


def suggest_name(session: Session, base: str) -> str:
    base = (base or "restored").strip()[: NAME_MAX - 12] or "restored"
    taken = existing_databases(session)
    first = f"{base}_restored"
    if first.lower() not in taken:
        return first
    n = 2
    while f"{first}_{n}".lower() in taken:
        n += 1
    return f"{first}_{n}"


# ---------------------------------------------------------------- restoring
@dataclass
class RestoreResult:
    database: str
    tables: int = 0
    rows: int = 0
    statements: int = 0
    warnings: int = 0  # server warnings about the data, e.g. a value that was cut to fit its column
    skipped: dict[str, int] = field(default_factory=dict)


NO_CREATE_PRIVILEGE = ("هذا المستخدم لا يملك صلاحية إنشاء قواعد بيانات على الخادم. "
                       "اطلب من مسؤول الخادم منحك هذه الصلاحية، أو استرجع النسخة بمستخدم آخر.")


def restore_file(session: Session, path: str | Path, new_name: str, *,
                 on_progress: Progress | None = None,
                 cancel: threading.Event | None = None) -> RestoreResult:
    """``session`` should be a dedicated connection; it ends up using the new database."""
    name = validate_name(new_name)
    p = Path(path)
    info = inspect_file(p)
    if info.multi:
        raise LawhError("هذا الملف يحتوي على أكثر من قاعدة بيانات واحدة، ولوح يسترجع قاعدة واحدة في كل مرة. "
                        "استخدم نسخة لقاعدة واحدة.")
    if name.lower() in existing_databases(session):
        raise LawhError(f"توجد قاعدة بيانات باسم «{name}» بالفعل. اختر اسماً آخر؛ لن يُكتب فوق قاعدة موجودة.")

    charset = f" CHARACTER SET {info.charset}" if info.charset and re.fullmatch(r"\w+", info.charset) else ""
    collate = f" COLLATE {info.collation}" if charset and info.collation and re.fullmatch(r"\w+", info.collation) else ""
    created = False
    res = RestoreResult(database=name)
    current = ""
    try:
        with session.cursor() as cur:
            try:
                cur.execute(f"CREATE DATABASE {quote_ident(name)}{charset}{collate}")
            except Exception as exc:  # raw PyMySQL error here; the cursor block only translates on exit
                err = translate(exc)
                if err.code in (1044, 1227, 1142):
                    raise LawhError(NO_CREATE_PRIVILEGE, err.details, err.code) from None
                if err.code == 1007:
                    raise LawhError(f"توجد قاعدة بيانات باسم «{name}» بالفعل. اختر اسماً آخر.") from None
                if err.code in (1115, 1273):  # unknown charset/collation on this server: use its default
                    cur.execute(f"CREATE DATABASE {quote_ident(name)}")
                else:
                    raise err from exc
            created = True
        session.use_database(name)
        with session.cursor() as cur:
            cur.execute("SET NAMES utf8mb4")
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            cur.execute("SET UNIQUE_CHECKS = 0")
            cur.execute("SET SQL_MODE = 'NO_AUTO_VALUE_ON_ZERO'")

        total = info.size

        def bytes_done(n: int) -> None:
            if on_progress:
                on_progress(n, total, current)
            if cancel is not None and cancel.is_set():
                raise Cancelled()

        for sql, line in iter_statements(_read_lines(p, bytes_done)):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            why = classify(sql)
            if why:
                res.skipped[why] = res.skipped.get(why, 0) + 1
                continue
            if "DEFINER" in sql[:600].upper():
                sql = strip_definer(sql[:600]) + sql[600:]
            is_insert = False
            m = _CREATE_TABLE.match(sql)
            if m:
                current = m.group(1).replace("``", "`")
                res.tables += 1
            elif m := _INSERT_NAME.match(sql):
                current = m.group(1).replace("``", "`")
                is_insert = True
            try:
                with session.cursor() as cur:
                    cur.execute(sql)
                    if is_insert:
                        res.rows += max(cur.rowcount, 0)
                    if getattr(cur, "warning_count", 0):
                        cur.execute("SHOW WARNINGS")
                        res.warnings += sum(1 for w in cur.fetchall() if w[1] not in DEPRECATION_WARNINGS)
            except LawhError as err:
                where = f" في الجدول «{current}»" if current else ""
                preview = sql if len(sql) <= 300 else sql[:297] + "..."
                raise LawhError(f"توقّف الاسترجاع عند السطر {line} من الملف{where}: {err.message} "
                                "حُذفت القاعدة الجديدة الناقصة، ولم تتأثر أي قاعدة أخرى.",
                                f"{err.details}\n\n{preview}", err.code) from None
            res.statements += 1
        with session.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 1")
            cur.execute("SET UNIQUE_CHECKS = 1")
    except BaseException as exc:
        if created:
            _drop_partial(session, name)
        if isinstance(exc, Cancelled):
            raise LawhError("أُلغي الاسترجاع، وحُذفت القاعدة الجديدة الناقصة. لم تتأثر أي قاعدة أخرى.") from None
        if isinstance(exc, Exception) and not isinstance(exc, LawhError):
            raise translate(exc) from exc
        raise
    log.info("restore tables=%d rows=%d statements=%d skipped=%s", res.tables, res.rows, res.statements, res.skipped)
    return res


def _drop_partial(session: Session, name: str) -> None:
    """Drop the database this restore created. Tries a fresh connection if the current one broke."""
    for attempt in range(2):
        try:
            s = session if attempt == 0 else session.clone()
            try:
                with s.cursor() as cur:
                    cur.execute(f"DROP DATABASE IF EXISTS {quote_ident(name)}")
                s.database = None
            finally:
                if s is not session:
                    s.close()
            log.info("dropped partial restore database")
            return
        except Exception:
            continue
    log.warning("could not drop partial restore database")
