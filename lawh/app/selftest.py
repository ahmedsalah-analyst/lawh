"""`Lawh.exe --self-test OUT.json`: check a built copy without opening a window.

Verifies that the bundled UI files, the keyring backend, PyMySQL (with the
cryptography extra) and openpyxl all work inside the frozen app. If the
environment variable LAWH_SELFTEST_PORT is set, it also connects to
root@127.0.0.1:<port> (a throwaway test server) and runs an export round trip.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path


def run(out_path: str) -> int:
    report: dict = {"frozen": bool(getattr(sys, "frozen", False)), "checks": {}}
    checks = report["checks"]

    def check(name, fn):
        try:
            checks[name] = {"ok": True, "value": fn()}
        except Exception:
            checks[name] = {"ok": False, "error": traceback.format_exc(limit=3)}

    from .. import __version__
    from .main import UI_DIR

    report["version"] = __version__
    check("ui_files", lambda: sorted(
        str(p.relative_to(UI_DIR)) for p in UI_DIR.rglob("*") if p.is_file()))
    def ui_required():
        required = ("index.html", "app.js", "app.css", "assets/icon.svg", "assets/lawh.ico",
                    "vendor/tabulator/tabulator.min.js", "vendor/fonts/ibm-plex-sans-arabic-arabic-400-normal.woff2")
        missing = [f for f in required if not (UI_DIR / f).exists()]
        if missing:
            raise FileNotFoundError(f"missing UI files: {missing}")
        return len(required)
    check("ui_required", ui_required)

    def keyring_backend():
        import keyring
        name = type(keyring.get_keyring()).__module__
        if "fail" in name or "null" in name:
            raise RuntimeError(f"no usable keyring backend: {name}")
        return name
    check("keyring", keyring_backend)

    def crypto():
        from cryptography.hazmat.primitives.asymmetric import rsa  # used by caching_sha2_password
        return rsa.__name__
    check("cryptography", crypto)
    check("webview", lambda: __import__("webview").__name__)

    def backup_modules():
        from ..transfer import sqldump, sqlrestore  # noqa: F401  (bundled into the frozen app?)
        from .. import backup_paths
        return backup_paths.ROOT_NAME
    check("backup_modules", backup_modules)

    port = os.environ.get("LAWH_SELFTEST_PORT")
    if port:
        def db_round_trip():
            from ..db import ConnectionConfig, Session
            from ..db.schema import describe_table, list_databases
            from ..transfer.excel_reader import preview
            from ..transfer.exporter import export_table
            with Session(ConnectionConfig(host="127.0.0.1", port=int(port), user="root")) as s:
                with s.cursor() as cur:
                    cur.execute("CREATE DATABASE IF NOT EXISTS lawh_selftest CHARACTER SET utf8mb4")
                    cur.execute("CREATE TABLE IF NOT EXISTS lawh_selftest.t (id INT PRIMARY KEY, name VARCHAR(20))")
                    cur.execute("REPLACE INTO lawh_selftest.t VALUES (1, 'أحمد')")
                out = Path(tempfile.mkdtemp()) / "t.xlsx"
                export_table(s, describe_table(s, "lawh_selftest", "t"), out)
                p = preview(out)
                # backup -> restore into a new database -> same row back
                from ..transfer.sqldump import dump_database
                from ..transfer.sqlrestore import restore_file
                sql = out.with_suffix(".sql")
                with s.clone() as c:
                    dump_database(c, "lawh_selftest", sql)
                with s.clone() as c:
                    restored = restore_file(c, sql, "lawh_selftest_restored")
                with s.cursor() as cur:
                    cur.execute("SELECT name FROM lawh_selftest_restored.t WHERE id = 1")
                    back = cur.fetchone()[0]
                    cur.execute("DROP DATABASE lawh_selftest_restored")
                    cur.execute("DROP DATABASE lawh_selftest")
                if back != p.sample[0][1]:
                    raise AssertionError(f"restored value differs: {back!r}")
                return {"databases": len(list_databases(s, include_system=True)), "exported": p.sample,
                        "restored_rows": restored.rows}
        check("db_round_trip", db_round_trip)

    report["ok"] = all(c["ok"] for c in checks.values())
    Path(out_path).write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0 if report["ok"] else 1
