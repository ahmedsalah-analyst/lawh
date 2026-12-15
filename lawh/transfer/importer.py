"""Import an Excel sheet into a table: append to an existing table, or create a new one.

All or nothing: rows go in one transaction, and a table created for the import
is dropped again if the import fails (CREATE TABLE commits implicitly in MySQL,
so a rollback alone would leave it behind). When a batch fails, it is retried row
by row inside a savepoint to tell the user which Excel row caused the error.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from ..db.browse import qualified
from ..db.schema import TableInfo, describe_table
from ..db.session import Session
from ..errors import LawhError, translate
from ..sql_text import quote_ident
from .excel_reader import FilePreview, iter_rows

log = logging.getLogger("lawh.import")

BATCH = 500
MAX_IDENT = 64
Progress = Callable[[int, int], None]


@dataclass
class ImportPlan:
    preview: FilePreview
    mode: Literal["append", "new_table"]
    database: str
    table: str
    # Excel header -> target column name; None skips that Excel column.
    mapping: dict[str, str | None] = field(default_factory=dict)
    add_id_column: bool = True  # new_table only: so the new table is editable in Lawh


@dataclass
class ImportResult:
    table: str
    inserted: int
    created_table: bool
    id_column: str | None = None


def _norm(name: str) -> str:
    return name.strip().lower()


def suggest_mapping(headers: list[str], table: TableInfo) -> dict[str, str | None]:
    """Match Excel headers to table columns by name (case-insensitive), not by position."""
    by_name = {_norm(c): c for c in table.column_names}
    return {h: by_name.get(_norm(h)) for h in headers}


def table_exists(session: Session, database: str, name: str) -> bool:
    with session.cursor() as cur:
        cur.execute("SELECT 1 FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
                    (database, name))
        return cur.fetchone() is not None


def suggest_table_name(session: Session, database: str, base: str) -> str:
    base = (base.strip() or "imported")[: MAX_IDENT - 4]
    name, n = base, 1
    while table_exists(session, database, name):
        n += 1
        name = f"{base}_{n}"
    return name


def _check_ident(name: str, what: str) -> None:
    if not name or not name.strip():
        raise LawhError(f"اكتب اسم {what}.")
    if len(name) > MAX_IDENT:
        raise LawhError(f"اسم {what} «{name[:20]}…» أطول من {MAX_IDENT} حرفاً.")
    if name != name.strip():
        raise LawhError(f"اسم {what} «{name}» يبدأ أو ينتهي بمسافة.")


def _selected(plan: ImportPlan) -> list[tuple[int, str]]:
    """(excel column index, target column) for mapped columns, validated."""
    headers = plan.preview.headers
    unknown = [h for h in plan.mapping if h not in headers]
    if unknown:
        raise LawhError(f"العمود «{unknown[0]}» غير موجود في الملف.")
    pairs = [(headers.index(h), t) for h, t in plan.mapping.items() if t]
    if not pairs:
        raise LawhError("اربط عموداً واحداً على الأقل من الملف بعمود في الجدول.")
    seen: dict[str, str] = {}
    for idx, target in pairs:
        if _norm(target) in seen:
            raise LawhError(f"العمود «{target}» مربوط بأكثر من عمود في الملف.")
        seen[_norm(target)] = headers[idx]
    return pairs


def _check_append(table: TableInfo, targets: list[str]) -> None:
    mapped = {_norm(t) for t in targets}
    for t in targets:
        table.column(t)
    for c in table.columns:
        required = not c.nullable and c.default is None and not c.auto_increment
        if required and _norm(c.name) not in mapped:
            raise LawhError(f"العمود «{c.name}» إلزامي في الجدول ولم يُربط بأي عمود من الملف.")


def _create_table(session: Session, plan: ImportPlan, pairs: list[tuple[int, str]]) -> str | None:
    _check_ident(plan.table, "الجدول")
    for _, t in pairs:
        _check_ident(t, "العمود")
    if table_exists(session, plan.database, plan.table):
        raise LawhError(f"يوجد جدول بالاسم «{plan.table}» مسبقاً. اختر اسماً آخر.", code=1050)
    types = plan.preview.sql_types()
    id_col = None
    defs = []
    if plan.add_id_column:
        taken = {_norm(t) for _, t in pairs}
        id_col = "id" if "id" not in taken else "lawh_id"
        if _norm(id_col) in taken:
            raise LawhError("الأسماء id و lawh_id مستخدمة كلاهما. غيّر اسم أحد الأعمدة أو ألغِ إضافة المعرّف.")
        defs.append(f"{quote_ident(id_col)} INT AUTO_INCREMENT PRIMARY KEY")
    defs += [f"{quote_ident(t)} {types[i]} NULL" for i, t in pairs]
    sql = (f"CREATE TABLE {quote_ident(plan.database)}.{quote_ident(plan.table)} "
           f"({', '.join(defs)}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")
    with session.cursor() as cur:
        cur.execute(sql)
    return id_col


def _to_text(v: Any) -> Any:
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def run_import(session: Session, plan: ImportPlan, on_progress: Progress | None = None) -> ImportResult:
    pairs = _selected(plan)
    created = False
    id_col = None
    text_cols: set[int] = set()
    if plan.mode == "append":
        table = describe_table(session, plan.database, plan.table)
        _check_append(table, [t for _, t in pairs])
    elif plan.mode == "new_table":
        id_col = _create_table(session, plan, pairs)
        created = True
        kinds = plan.preview.kinds()
        text_cols = {i for i, _ in pairs if kinds[i] == "text"}  # mixed columns: store numbers as text
    else:
        raise LawhError("طريقة استيراد غير معروفة.")

    total = plan.preview.total_rows
    done = 0
    try:
        if created:
            table = describe_table(session, plan.database, plan.table)
        cols = ", ".join(quote_ident(t) for _, t in pairs)
        marks = ", ".join(["%s"] * len(pairs))
        insert = f"INSERT INTO {qualified(table)} ({cols}) VALUES ({marks})"
        with session.transaction() as cur:
            batch: list[list[Any]] = []
            rownums: list[int] = []

            def flush():
                nonlocal done
                if not batch:
                    return
                cur.execute("SAVEPOINT lawh_batch")
                try:
                    cur.executemany(insert, batch)
                except Exception as batch_exc:
                    cur.execute("ROLLBACK TO SAVEPOINT lawh_batch")
                    for rn, values in zip(rownums, batch):
                        try:
                            cur.execute(insert, values)
                        except Exception as row_exc:
                            err = translate(row_exc)
                            raise LawhError(f"الصف رقم {rn} في الملف: {err.message}",
                                            err.details, err.code) from row_exc
                    raise translate(batch_exc) from batch_exc
                done += len(batch)
                batch.clear()
                rownums.clear()
                if on_progress:
                    on_progress(done, total)

            for rn, values in iter_rows(plan.preview.path, plan.preview.sheet):
                batch.append([_to_text(values[i]) if i in text_cols else values[i] for i, _ in pairs])
                rownums.append(rn)
                if len(batch) >= BATCH:
                    flush()
            flush()
    except BaseException:
        if created:
            try:
                with session.cursor() as cur:
                    cur.execute(f"DROP TABLE IF EXISTS {quote_ident(plan.database)}.{quote_ident(plan.table)}")
            except Exception:
                log.warning("could not drop table created by failed import")
        raise
    log.info("import mode=%s rows=%d created=%s", plan.mode, done, created)
    return ImportResult(plan.table, done, created, id_col)
