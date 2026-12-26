"""Export a whole table, or the rows matching the current search/filters, to .xlsx or .csv.

Rows are streamed (unbuffered cursor) so large tables do not fill memory.
The file is written to a temporary name and renamed at the end, so a failed
export never leaves a half-written file under the user's chosen name.
"""

from __future__ import annotations

import csv
import datetime as dt
import logging
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Literal

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

from pymysql.cursors import SSCursor

from ..db.browse import build_order, build_where, qualified
from ..db.schema import TableInfo
from ..db.session import Session
from ..errors import LawhError, translate
from ..sql_text import quote_ident

log = logging.getLogger("lawh.export")

EXCEL_MAX_ROWS = 1_048_575  # sheet limit minus the header row
SAFE_INT = 2**53  # Excel stores numbers as doubles; bigger integers lose digits
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
Progress = Callable[[int, int], None]


@dataclass
class ExportResult:
    path: str
    rows: int


def _plain(v: Any) -> Any:
    """Values both writers understand."""
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex()
    if isinstance(v, dt.timedelta):  # MySQL TIME
        secs = int(v.total_seconds())
        sign, secs = ("-", -secs) if secs < 0 else ("", secs)
        return f"{sign}{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"
    if isinstance(v, int) and not isinstance(v, bool) and abs(v) >= SAFE_INT:
        return str(v)
    if isinstance(v, (set, frozenset)):  # MySQL SET
        return ",".join(sorted(v))
    return v


_EXCEL_LAST = dt.datetime(9999, 12, 31, 23, 59, 59)


def _xlsx_cell(ws, v: Any):
    v = _plain(v)
    if isinstance(v, dt.date) and (v.year < 1900 or (isinstance(v, dt.datetime) and v >= _EXCEL_LAST)):
        # Excel cannot store dates before 1900 or at the very end of 9999: keep them as text, nothing is lost
        v = v.isoformat(sep=" ") if isinstance(v, dt.datetime) else v.isoformat()
    if isinstance(v, str):
        v = _ILLEGAL_XML.sub("", v)
        cell = WriteOnlyCell(ws, value=v)
        cell.data_type = "s"  # never let "=..." become a formula
        return cell
    if isinstance(v, Decimal):
        # Excel keeps 15 significant digits; longer decimals go out as text so no digit is lost
        return float(v) if len(v.as_tuple().digits) <= 15 else str(v)
    return v


def _csv_value(v: Any) -> Any:
    v = _plain(v)
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, str) and v.startswith(_FORMULA_START):
        return "'" + v  # stop Excel from evaluating it as a formula when the CSV is opened
    return v


def _sheet_title(name: str) -> str:
    title = re.sub(r"[\[\]:*?/\\]", "_", name)[:31]
    return title or "Sheet1"


def export_table(session: Session, table: TableInfo, path: str | Path, *,
                 fmt: Literal["xlsx", "csv"] = "xlsx",
                 scope: Literal["all", "filtered"] = "all",
                 search: str = "", filters: dict[str, str] | None = None,
                 sort_column: str | None = None, sort_desc: bool = False,
                 on_progress: Progress | None = None) -> ExportResult:
    if fmt not in ("xlsx", "csv"):
        raise LawhError("صيغة تصدير غير معروفة.")
    if scope == "filtered":
        where, params = build_where(table, search, filters)
    else:
        where, params = "", []
    order = build_order(table, sort_column, sort_desc)
    src = qualified(table)
    cols = ", ".join(quote_ident(c) for c in table.column_names)

    with session.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {src}{where}", params)
        total = int(cur.fetchone()[0])
    if fmt == "xlsx" and total > EXCEL_MAX_ROWS:
        raise LawhError(f"عدد الصفوف ({total:,}) أكبر من الحد الأقصى لورقة Excel. صدّر بصيغة CSV بدلاً من ذلك.")

    target = Path(path)
    tmp = target.with_name(target.name + ".part")
    done = 0
    try:
        with session.cursor(SSCursor) as cur:
            cur.execute(f"SELECT {cols} FROM {src}{where}{order}", params)
            if fmt == "xlsx":
                wb = Workbook(write_only=True)
                ws = wb.create_sheet(_sheet_title(table.name))
                ws.sheet_view.rightToLeft = True
                ws.freeze_panes = "A2"
                bold = Font(bold=True)
                header = []
                for name in table.column_names:
                    c = WriteOnlyCell(ws, value=name)
                    c.font, c.data_type = bold, "s"
                    header.append(c)
                ws.append(header)
                while rows := cur.fetchmany(2000):
                    for row in rows:
                        ws.append([_xlsx_cell(ws, v) for v in row])
                    done += len(rows)
                    if on_progress:
                        on_progress(done, total)
                wb.save(tmp)
            else:
                with open(tmp, "w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel shows Arabic correctly
                    w = csv.writer(f)
                    w.writerow(table.column_names)
                    while rows := cur.fetchmany(2000):
                        w.writerows([_csv_value(v) for v in row] for row in rows)
                        done += len(rows)
                        if on_progress:
                            on_progress(done, total)
        os.replace(tmp, target)
    except BaseException as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        if isinstance(exc, Exception) and not isinstance(exc, LawhError):
            raise translate(exc) from exc
        raise
    log.info("export fmt=%s scope=%s rows=%d", fmt, scope, done)
    return ExportResult(str(target), done)


@dataclass
class DatabaseExportResult:
    path: str
    tables: int
    rows: int
    sheets: int


def _unique_title(name: str, used: set[str], part: int = 1) -> str:
    """A sheet title (31 chars max) not used yet; part 2+ becomes «name (2)»."""
    suffix = "" if part == 1 else f" ({part})"
    base = _sheet_title(name)[: 31 - len(suffix)] + suffix
    title, n = base, 2
    while title.lower() in used:
        extra = f"~{n}"
        title = _sheet_title(name)[: 31 - len(suffix) - len(extra)] + extra + suffix
        n += 1
    used.add(title.lower())
    return title


def export_database(session: Session, db: str, path: str | Path, *,
                    on_progress: Callable[[str, int, int, int], None] | None = None,
                    cancel=None) -> DatabaseExportResult:
    """Every table of ``db`` into one .xlsx, one sheet per table (views are not included).
    A table longer than one sheet continues on «name (2)», «name (3)», ...
    Progress: (table, index, count, rows_done)."""
    from ..db.schema import describe_table, list_tables
    from .sqldump import Cancelled

    tables = [t.name for t in list_tables(session, db) if not t.is_view]
    if not tables:
        raise LawhError(f"لا توجد جداول في «{db}» لتصديرها.")
    target = Path(path)
    tmp = target.with_name(target.name + ".part")
    rows_done = sheets = 0
    used: set[str] = set()
    bold = Font(bold=True)
    try:
        wb = Workbook(write_only=True)
        for i, t in enumerate(tables, 1):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            if on_progress:
                on_progress(t, i, len(tables), rows_done)
            info = describe_table(session, db, t)
            cols = ", ".join(quote_ident(c) for c in info.column_names)

            def new_sheet(part: int):
                ws = wb.create_sheet(_unique_title(t, used, part))
                ws.sheet_view.rightToLeft = True
                ws.freeze_panes = "A2"
                header = []
                for name in info.column_names:
                    c = WriteOnlyCell(ws, value=name)
                    c.font, c.data_type = bold, "s"
                    header.append(c)
                ws.append(header)
                return ws

            part, in_sheet = 1, 0
            ws = new_sheet(part)
            sheets += 1
            with session.cursor(SSCursor) as cur:
                cur.execute(f"SELECT {cols} FROM {quote_ident(db)}.{quote_ident(t)}")
                while rows := cur.fetchmany(2000):
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    for row in rows:
                        if in_sheet >= EXCEL_MAX_ROWS:
                            part += 1
                            ws = new_sheet(part)
                            sheets += 1
                            in_sheet = 0
                        ws.append([_xlsx_cell(ws, v) for v in row])
                        in_sheet += 1
                    rows_done += len(rows)
                    if on_progress:
                        on_progress(t, i, len(tables), rows_done)
        wb.save(tmp)
        os.replace(tmp, target)
    except BaseException as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        if isinstance(exc, Exception) and not isinstance(exc, LawhError):
            raise translate(exc) from exc
        raise
    log.info("export database tables=%d sheets=%d rows=%d", len(tables), sheets, rows_done)
    return DatabaseExportResult(str(target), len(tables), rows_done, sheets)
