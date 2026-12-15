"""Apply a batch of edits ("حفظ التغييرات") in one transaction.

Rows are identified by the table's real primary key, never by "the first column".
Each UPDATE/DELETE must match exactly one row, otherwise everything is rolled back.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..errors import LawhError, ReadOnlyTableError, RowChangedError
from ..sql_text import quote_ident
from .browse import qualified
from .schema import TableInfo
from .session import Session

log = logging.getLogger("lawh.edit")


@dataclass
class RowUpdate:
    key: dict[str, Any]  # original primary-key values of the row
    values: dict[str, Any]  # column -> new value (None means NULL)


@dataclass
class ChangeSet:
    updates: list[RowUpdate] = field(default_factory=list)
    inserts: list[dict[str, Any]] = field(default_factory=list)
    deletes: list[dict[str, Any]] = field(default_factory=list)  # primary-key values

    @property
    def empty(self) -> bool:
        return not (self.updates or self.inserts or self.deletes)


@dataclass
class ApplyResult:
    updated: int = 0
    inserted: int = 0
    deleted: int = 0
    inserted_ids: list[int] = field(default_factory=list)


def _key_clause(table: TableInfo, key: dict[str, Any]) -> tuple[str, list[Any]]:
    if set(key) != set(table.primary_key):
        raise LawhError("بيانات تحديد الصف غير مكتملة. أعد تحميل الجدول ثم حاول مرة أخرى.")
    parts, params = [], []
    for k in table.primary_key:
        if key[k] is None:
            parts.append(f"{quote_ident(k)} IS NULL")
        else:
            parts.append(f"{quote_ident(k)} = %s")
            params.append(key[k])
    return " AND ".join(parts), params


def apply_changes(session: Session, table: TableInfo, changes: ChangeSet) -> ApplyResult:
    if not table.editable:
        raise ReadOnlyTableError(table.name)
    result = ApplyResult()
    if changes.empty:
        return result
    src = qualified(table)
    with session.transaction() as cur:
        for upd in changes.updates:
            if not upd.values:
                continue
            for col in upd.values:
                table.column(col)
            where, wparams = _key_clause(table, upd.key)
            sets = ", ".join(f"{quote_ident(c)} = %s" for c in upd.values)
            cur.execute(f"UPDATE {src} SET {sets} WHERE {where}", [*upd.values.values(), *wparams])
            if cur.rowcount != 1:
                raise RowChangedError(f"UPDATE matched {cur.rowcount} rows")
            result.updated += 1
        for key in changes.deletes:
            where, wparams = _key_clause(table, key)
            cur.execute(f"DELETE FROM {src} WHERE {where}", wparams)
            if cur.rowcount != 1:
                raise RowChangedError(f"DELETE matched {cur.rowcount} rows")
            result.deleted += 1
        for row in changes.inserts:
            for col in row:
                table.column(col)
            if row:
                cols = ", ".join(quote_ident(c) for c in row)
                marks = ", ".join(["%s"] * len(row))
                cur.execute(f"INSERT INTO {src} ({cols}) VALUES ({marks})", list(row.values()))
            else:
                cur.execute(f"INSERT INTO {src} () VALUES ()")
            result.inserted += 1
            result.inserted_ids.append(cur.lastrowid)
    log.info("applied edits table=%s updated=%d deleted=%d inserted=%d",
             table.name, result.updated, result.deleted, result.inserted)
    return result
