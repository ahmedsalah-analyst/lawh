"""Run SQL typed by the user: any statement type, several statements per script,
a confirmation step for destructive statements, and a row cap on results."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from pymysql.cursors import SSCursor

from ..errors import ConfirmationRequired, LawhError
from ..sql_text import analyze, split_statements
from .session import Session

log = logging.getLogger("lawh.sql")

DEFAULT_MAX_ROWS = 1000


@dataclass
class StatementResult:
    sql: str
    columns: list[str] | None  # None for statements without a result set
    rows: list[tuple]
    affected: int
    truncated: bool
    elapsed_ms: int

    @property
    def is_query(self) -> bool:
        return self.columns is not None


def run_sql(session: Session, sql: str, *, confirmed: bool = False,
            max_rows: int = DEFAULT_MAX_ROWS) -> list[StatementResult]:
    statements = split_statements(sql or "")
    if not statements:
        raise LawhError("اكتب أمر SQL أولاً.")
    warnings = analyze(statements)
    if warnings and not confirmed:
        raise ConfirmationRequired(warnings)

    results: list[StatementResult] = []
    with session.transaction(SSCursor) as cur:
        for original, _ in statements:
            t0 = time.perf_counter()
            cur.execute(original)
            if cur.description is not None:
                columns = [d[0] for d in cur.description]
                rows = list(cur.fetchmany(max_rows + 1))
                truncated = len(rows) > max_rows
                rows = rows[:max_rows]
                # drain the rest of an unbuffered result before the next statement
                while truncated and cur.fetchmany(10_000):
                    pass
                affected = len(rows)
            else:
                columns, rows, truncated = None, [], False
                affected = max(cur.rowcount, 0)
            results.append(StatementResult(original, columns, rows, affected, truncated,
                                           int((time.perf_counter() - t0) * 1000)))
    session.refresh_current_database()  # a USE statement may have changed it
    log.info("ran sql statements=%d confirmed=%s", len(results), bool(warnings))
    return results
