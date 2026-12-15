"""Server-side paging, search, per-column filters and sorting.

Everything the user types goes in as a bound parameter; identifiers are checked
against the table's real columns and then quoted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..errors import LawhError
from ..sql_text import LIKE_ESCAPE, contains_pattern, quote_ident
from .schema import TableInfo
from .session import Session

MAX_PAGE_SIZE = 1000


@dataclass
class PageRequest:
    page: int = 1
    page_size: int = 100
    search: str = ""
    filters: dict[str, str] = field(default_factory=dict)
    sort_column: str | None = None
    sort_desc: bool = False


@dataclass
class Page:
    columns: list[str]
    rows: list[tuple]
    total: int
    page: int
    page_size: int

    @property
    def page_count(self) -> int:
        return max(1, -(-self.total // self.page_size))


def qualified(table: TableInfo) -> str:
    return f"{quote_ident(table.database)}.{quote_ident(table.name)}"


def build_where(table: TableInfo, search: str = "", filters: dict[str, str] | None = None) -> tuple[str, list[Any]]:
    """WHERE clause for a free-text search over all columns plus per-column filters."""
    clauses: list[str] = []
    params: list[Any] = []
    like = f"LIKE %s ESCAPE '{LIKE_ESCAPE}'"
    search = (search or "").strip()
    if search:
        parts = [f"CAST({quote_ident(c)} AS CHAR) {like}" for c in table.column_names]
        clauses.append("(" + " OR ".join(parts) + ")")
        params.extend([contains_pattern(search)] * len(parts))
    for col, text in (filters or {}).items():
        text = (text or "").strip()
        if not text:
            continue
        table.column(col)  # raises if unknown
        clauses.append(f"CAST({quote_ident(col)} AS CHAR) {like}")
        params.append(contains_pattern(text))
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def build_order(table: TableInfo, sort_column: str | None, sort_desc: bool) -> str:
    keys: list[str] = []
    if sort_column:
        table.column(sort_column)
        keys.append(f"{quote_ident(sort_column)} {'DESC' if sort_desc else 'ASC'}")
    # primary key as tie-breaker keeps pages stable
    keys += [quote_ident(k) for k in table.primary_key if k != sort_column]
    return (" ORDER BY " + ", ".join(keys)) if keys else ""


def fetch_page(session: Session, table: TableInfo, req: PageRequest) -> Page:
    if not (1 <= req.page_size <= MAX_PAGE_SIZE):
        raise LawhError(f"عدد الصفوف في الصفحة يجب أن يكون بين 1 و {MAX_PAGE_SIZE}.")
    where, params = build_where(table, req.search, req.filters)
    order = build_order(table, req.sort_column, req.sort_desc)
    cols = ", ".join(quote_ident(c) for c in table.column_names)
    src = qualified(table)
    with session.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {src}{where}", params)
        total = int(cur.fetchone()[0])
        pages = max(1, -(-total // req.page_size))
        page = min(max(1, req.page), pages)
        cur.execute(
            f"SELECT {cols} FROM {src}{where}{order} LIMIT %s OFFSET %s",
            [*params, req.page_size, (page - 1) * req.page_size],
        )
        rows = list(cur.fetchall())
    return Page(table.column_names, rows, total, page, req.page_size)
