"""Read .xlsx files for import: streaming rows, a 10-row preview, and per-column
type inference used when the import creates a new table.

Rules: the first row is the header; fully empty rows are skipped; empty cells
and empty strings become None (NULL).
"""

from __future__ import annotations

import datetime as dt
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from ..errors import LawhError, translate

PREVIEW_ROWS = 10
INT_MIN, INT_MAX = -(2**31), 2**31 - 1
BIGINT_MIN, BIGINT_MAX = -(2**63), 2**63 - 1


def _open(path: str | Path):
    p = Path(path)
    if p.suffix.lower() == ".xls":
        raise LawhError("صيغة xls القديمة غير مدعومة. افتح الملف في Excel واحفظه بصيغة xlsx ثم حاول مرة أخرى.")
    if p.suffix.lower() not in (".xlsx", ".xlsm"):
        raise LawhError("اختر ملف Excel بصيغة xlsx.")
    try:
        return load_workbook(p, read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError) as exc:
        raise LawhError("تعذّر قراءة الملف. ربما هو تالف أو ليس ملف Excel حقيقياً.",
                        f"{type(exc).__name__}: {exc}") from exc
    except OSError as exc:
        raise translate(exc) from exc


def _sheet(wb, sheet: str | None):
    if sheet is None:
        return wb.worksheets[0]
    if sheet not in wb.sheetnames:
        raise LawhError(f"الورقة «{sheet}» غير موجودة في الملف.")
    return wb[sheet]


def _clean(v: Any) -> Any:
    if isinstance(v, str) and v == "":
        return None
    return v


def normalize_headers(raw: list[Any]) -> list[str]:
    """Header names: trimmed, blanks named 'عمود N', duplicates suffixed _2, _3..."""
    width = 0
    for i, v in enumerate(raw):
        if v is not None and str(v).strip():
            width = i + 1
    names: list[str] = []
    seen: dict[str, int] = {}
    for i in range(width):
        v = raw[i]
        name = str(v).strip() if v is not None and str(v).strip() else f"عمود {i + 1}"
        key = name.lower()
        if key in seen:
            seen[key] += 1
            name = f"{name}_{seen[key]}"
        else:
            seen[key] = 1
        names.append(name)
    return names


def iter_rows(path: str | Path, sheet: str | None = None) -> Iterator[tuple[int, list[Any]]]:
    """Yield (excel_row_number, values) for data rows, values aligned to the header width."""
    wb = _open(path)
    try:
        rows = _sheet(wb, sheet).iter_rows(values_only=True)
        header = next(rows, None)
        if header is None:
            return
        width = len(normalize_headers(list(header)))
        for n, row in enumerate(rows, start=2):
            values = [_clean(v) for v in list(row)[:width]]
            values += [None] * (width - len(values))
            if any(v is not None for v in values):
                yield n, values
    finally:
        wb.close()


@dataclass
class ColumnStats:
    nulls: int = 0
    ints: int = 0
    floats: int = 0
    bools: int = 0
    dates: int = 0  # date, or datetime at exactly midnight
    datetimes: int = 0
    times: int = 0
    texts: int = 0
    max_len: int = 0
    min_int: int = 0
    max_int: int = 0

    def add(self, v: Any) -> None:
        if v is None:
            self.nulls += 1
        elif isinstance(v, bool):
            self.bools += 1
        elif isinstance(v, int):
            self.ints += 1
            self.min_int, self.max_int = min(self.min_int, v), max(self.max_int, v)
        elif isinstance(v, float):
            self.floats += 1
        elif isinstance(v, dt.datetime):
            if v.time() == dt.time(0):
                self.dates += 1
            else:
                self.datetimes += 1
        elif isinstance(v, dt.date):
            self.dates += 1
        elif isinstance(v, dt.time):
            self.times += 1
        else:
            self.texts += 1
        if v is not None:
            self.max_len = max(self.max_len, len(str(v)))

    @property
    def kind(self) -> str:
        """One of: text, int, bigint, float, bool, date, datetime, time."""
        non_null = self.ints + self.floats + self.bools + self.dates + self.datetimes + self.times + self.texts
        if non_null == 0 or self.texts:
            return "text"
        if self.ints + self.floats == non_null:
            if self.floats:
                return "float"
            in_int = INT_MIN <= self.min_int and self.max_int <= INT_MAX
            in_big = BIGINT_MIN <= self.min_int and self.max_int <= BIGINT_MAX
            return "int" if in_int else "bigint" if in_big else "text"
        if self.bools == non_null:
            return "bool"
        if self.dates + self.datetimes == non_null:
            return "datetime" if self.datetimes else "date"
        if self.times == non_null:
            return "time"
        return "text"  # mixed kinds

    def sql_type(self, text_as_long: bool = False) -> str:
        return {
            "int": "INT", "bigint": "BIGINT", "float": "DOUBLE", "bool": "TINYINT(1)",
            "date": "DATE", "datetime": "DATETIME", "time": "TIME",
        }.get(self.kind) or _text_type(self.max_len, text_as_long)


def _text_type(max_len: int, force_long: bool) -> str:
    if max_len > 16_000:
        return "LONGTEXT"
    if force_long or max_len > 255:
        return "TEXT"
    return "VARCHAR(255)"


KIND_LABELS = {
    "text": "نص", "int": "عدد صحيح", "bigint": "عدد صحيح كبير", "float": "عدد عشري",
    "bool": "نعم/لا", "date": "تاريخ", "datetime": "تاريخ ووقت", "time": "وقت",
}


@dataclass
class FilePreview:
    path: str
    sheet: str
    sheet_names: list[str]
    headers: list[str]
    sample: list[list[Any]]
    total_rows: int
    stats: list[ColumnStats] = field(repr=False)

    def sql_types(self) -> list[str]:
        """Column types for a new table; falls back to TEXT when VARCHARs would exceed MySQL's row size."""
        types = [s.sql_type() for s in self.stats]
        if sum(255 * 4 for t in types if t.startswith("VARCHAR")) > 60_000:
            types = [s.sql_type(text_as_long=True) for s in self.stats]
        return types

    def kinds(self) -> list[str]:
        return [s.kind for s in self.stats]


def preview(path: str | Path, sheet: str | None = None) -> FilePreview:
    """One full pass over the sheet: header, first rows, row count and column types."""
    wb = _open(path)
    try:
        ws = _sheet(wb, sheet)
        names, title = list(wb.sheetnames), ws.title
        first = next(ws.iter_rows(max_row=1, values_only=True), None)
    finally:
        wb.close()
    if first is None:
        raise LawhError("الورقة فارغة.")
    headers = normalize_headers(list(first))
    if not headers:
        raise LawhError("الصف الأول في الورقة فارغ. يجب أن يحتوي أسماء الأعمدة.")
    stats = [ColumnStats() for _ in headers]
    sample: list[list[Any]] = []
    total = 0
    for _, values in iter_rows(path, title):
        total += 1
        if len(sample) < PREVIEW_ROWS:
            sample.append(values)
        for s, v in zip(stats, values):
            s.add(v)
    return FilePreview(str(path), title, names, headers, sample, total, stats)
