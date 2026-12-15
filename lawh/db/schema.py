"""Read database structure from information_schema, including the real primary key."""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import LawhError
from .session import Session

SYSTEM_DATABASES = frozenset({"information_schema", "mysql", "performance_schema", "sys"})


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str  # e.g. "int", "varchar"
    column_type: str  # e.g. "int unsigned", "varchar(50)"
    nullable: bool
    default: str | None
    auto_increment: bool
    max_length: int | None


@dataclass(frozen=True)
class TableRef:
    name: str
    is_view: bool


@dataclass(frozen=True)
class TableInfo:
    database: str
    name: str
    columns: tuple[Column, ...]
    primary_key: tuple[str, ...]
    is_view: bool = False

    @property
    def editable(self) -> bool:
        return bool(self.primary_key) and not self.is_view

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def column(self, name: str) -> Column:
        for c in self.columns:
            if c.name == name:
                return c
        raise LawhError(f"العمود «{name}» غير موجود في الجدول «{self.name}».")


def list_databases(session: Session, include_system: bool = False) -> list[str]:
    with session.cursor() as cur:
        cur.execute("SHOW DATABASES")
        names = [r[0] for r in cur.fetchall()]
    if not include_system:
        names = [n for n in names if n.lower() not in SYSTEM_DATABASES]
    return sorted(names, key=str.lower)


def list_tables(session: Session, database: str) -> list[TableRef]:
    with session.cursor() as cur:
        cur.execute(
            "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME",
            (database,),
        )
        return [TableRef(name, ttype != "BASE TABLE") for name, ttype in cur.fetchall()]


def describe_table(session: Session, database: str, table: str) -> TableInfo:
    with session.cursor() as cur:
        cur.execute(
            "SELECT TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
            (database, table),
        )
        row = cur.fetchone()
        if row is None:
            raise LawhError(f"الجدول «{table}» غير موجود في «{database}». ربما حُذف أو تغيّر اسمه.", code=1146)
        is_view = row[0] != "BASE TABLE"
        cur.execute(
            "SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, CHARACTER_MAXIMUM_LENGTH "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
            "ORDER BY ORDINAL_POSITION",
            (database, table),
        )
        columns = tuple(
            Column(
                name=r[0],
                data_type=r[1].lower(),
                column_type=r[2],
                nullable=r[3] == "YES",
                default=r[4],
                auto_increment="auto_increment" in (r[5] or "").lower(),
                max_length=int(r[6]) if r[6] is not None else None,
            )
            for r in cur.fetchall()
        )
        cur.execute(
            "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND CONSTRAINT_NAME = 'PRIMARY' "
            "ORDER BY ORDINAL_POSITION",
            (database, table),
        )
        pk = tuple(r[0] for r in cur.fetchall())
    return TableInfo(database, table, columns, pk, is_view)
