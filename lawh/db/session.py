"""One connection per user session.

* autocommit is ON, so plain reads never hold an old snapshot; writes go through
  ``transaction()`` which BEGINs and COMMITs/ROLLBACKs explicitly.
* FOUND_ROWS makes UPDATE's rowcount mean "rows matched", which is how edits
  detect a row that changed or vanished since it was loaded.
* A lock serialises access: pywebview calls the Python API from worker threads.
"""

from __future__ import annotations

import logging
import ssl as ssl_module
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Iterator

import pymysql
from pymysql.constants import CLIENT
from pymysql.cursors import Cursor

from ..errors import LawhError, translate

log = logging.getLogger("lawh.db")


@dataclass(frozen=True)
class ConnectionConfig:
    host: str = "localhost"
    port: int = 3306
    user: str = "root"
    password: str = field(default="", repr=False)
    ssl: bool = False
    database: str | None = None
    connect_timeout: int = 10


def _ssl_context() -> ssl_module.SSLContext:
    # Encrypts the connection. Servers usually use self-signed certificates
    # (MySQL generates one on install), so the certificate is not verified.
    ctx = ssl_module.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl_module.CERT_NONE
    return ctx


class Session:
    def __init__(self, config: ConnectionConfig):
        self.config = config
        self.database: str | None = config.database
        self._conn: pymysql.connections.Connection | None = None
        self._lock = threading.RLock()

    # ---- lifecycle
    def connect(self) -> "Session":
        c = self.config
        if not c.host.strip():
            raise LawhError("اكتب عنوان الخادم.")
        if not (0 < int(c.port) < 65536):
            raise LawhError("رقم المنفذ يجب أن يكون بين 1 و 65535.")
        kwargs = dict(
            host=c.host.strip(),
            port=int(c.port),
            user=c.user,
            password=c.password,
            database=c.database or None,
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=c.connect_timeout,
            client_flag=CLIENT.FOUND_ROWS,
        )
        if c.ssl:
            kwargs["ssl"] = _ssl_context()
        try:
            self._conn = pymysql.connect(**kwargs)
        except Exception as exc:
            err = translate(exc)
            log.warning("connect failed code=%s ssl=%s", err.code, c.ssl)
            raise err from exc
        log.info("connected ssl=%s", c.ssl)
        return self

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None

    def __enter__(self) -> "Session":
        return self.connect() if self._conn is None else self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def connected(self) -> bool:
        return self._conn is not None and self._conn.open

    # ---- internals
    def _ensure(self) -> pymysql.connections.Connection:
        if self._conn is None:
            raise LawhError("لا يوجد اتصال بالخادم. اتصل أولاً.")
        before = self._conn.thread_id()
        self._conn.ping(reconnect=True)
        if self._conn.thread_id() != before and self.database:
            self._conn.select_db(self.database)  # reconnect drops the selected database
        return self._conn

    @contextmanager
    def cursor(self, cursor_class: type[Cursor] = Cursor) -> Iterator[Cursor]:
        """Cursor for reads (autocommit). Errors come out as LawhError."""
        with self._lock:
            try:
                conn = self._ensure()
                cur = conn.cursor(cursor_class)
                try:
                    yield cur
                finally:
                    cur.close()
            except LawhError:
                raise
            except Exception as exc:
                raise translate(exc) from exc

    @contextmanager
    def transaction(self, cursor_class: type[Cursor] = Cursor) -> Iterator[Cursor]:
        """All-or-nothing block: COMMIT on success, ROLLBACK on any exception."""
        with self._lock:
            try:
                conn = self._ensure()
                conn.begin()
            except Exception as exc:
                raise translate(exc) from exc
            cur = conn.cursor(cursor_class)
            try:
                yield cur
                cur.close()
                conn.commit()
            except BaseException as exc:
                try:
                    cur.close()
                    conn.rollback()
                except Exception:
                    pass
                if isinstance(exc, Exception) and not isinstance(exc, LawhError):
                    raise translate(exc) from exc
                raise

    # ---- public helpers
    def clone(self) -> "Session":
        """A second connection for long imports/exports, so browsing is not blocked meanwhile."""
        return Session(replace(self.config, database=self.database)).connect()

    def use_database(self, name: str) -> None:
        with self.cursor():
            self._conn.select_db(name)  # type: ignore[union-attr]
        self.database = name

    def refresh_current_database(self) -> str | None:
        with self.cursor() as cur:
            cur.execute("SELECT DATABASE()")
            self.database = cur.fetchone()[0]
        return self.database

    def is_encrypted(self) -> bool:
        with self.cursor() as cur:
            cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            row = cur.fetchone()
        return bool(row and row[1])
