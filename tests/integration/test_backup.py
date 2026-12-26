"""Backup -> restore round trips, safety rules, and files from other tools (mysqldump, phpMyAdmin)."""

import itertools
import os
import re
import subprocess
import threading
from pathlib import Path

import pymysql
import pytest
from openpyxl import load_workbook

from lawh.db import ConnectionConfig, Session
from lawh.db.schema import count_rows, database_info
from lawh.errors import LawhError
from lawh.transfer import exporter
from lawh.transfer.exporter import export_database
from lawh.transfer.sqldump import COMPLETE_MARKER, dump_database
from lawh.transfer.sqlrestore import NO_CREATE_PRIVILEGE, inspect_file, restore_file, suggest_name

pytestmark = pytest.mark.integration

MYSQLDUMP = os.environ.get("LAWH_MYSQLDUMP", r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe")
_n = itertools.count()

RICH_SQL = r"""
CREATE TABLE customers (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(80) NOT NULL, note TEXT,
  created TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE KEY uq_name (name));
CREATE TABLE z_products (id INT PRIMARY KEY, title VARCHAR(50));
CREATE TABLE a_items (id INT PRIMARY KEY, product_id INT, qty INT, line_total INT AS (qty * 2) STORED,
  plus_one INT AS (qty + 1) VIRTUAL, secret INT INVISIBLE DEFAULT 7,
  CONSTRAINT fk_items_product FOREIGN KEY (product_id) REFERENCES z_products (id) ON DELETE CASCADE);
CREATE TABLE orders (id INT AUTO_INCREMENT PRIMARY KEY, customer_id INT NOT NULL, total DECIMAL(12,2),
  status ENUM('new','paid'), tags SET('a','b','c'), KEY idx_status (status),
  CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id) REFERENCES customers (id));
CREATE TABLE weird (id INT PRIMARY KEY, s VARCHAR(100), b VARBINARY(10), blb BLOB, bt BIT(3), d DATE,
  dtm DATETIME(6), tm TIME(3), j JSON, f DOUBLE, dc DECIMAL(30,10), big BIGINT UNSIGNED, z INT);
CREATE TABLE `اسم عربي` (`رقم` INT PRIMARY KEY, `back``tick` VARCHAR(10));
CREATE TABLE empty_t (id INT PRIMARY KEY);
CREATE TABLE autozero (id INT AUTO_INCREMENT PRIMARY KEY, v VARCHAR(5));
"""


def run_script(cur, script):
    for stmt in [s.strip() for s in script.split(";\n") if s.strip()]:
        cur.execute(stmt)


def seed_rich(cur):
    run_script(cur, RICH_SQL)
    cur.executemany("INSERT INTO customers (name, note) VALUES (%s, %s)",
                    [("أحمد", "عميل قديم"), ("O'Brien", "quote ' and \" and \\ and ; done"),
                     ("tab\tnew\nline", None), ("😀 emoji", "")])
    cur.executemany("INSERT INTO z_products VALUES (%s,%s)", [(1, "قلم"), (2, "كتاب")])
    cur.executemany("INSERT INTO a_items (id, product_id, qty) VALUES (%s,%s,%s)", [(1, 1, 3), (2, 2, 5)])
    cur.executemany("INSERT INTO orders (customer_id, total, status, tags) VALUES (%s,%s,%s,%s)",
                    [(1, "10.50", "new", "a,c"), (2, None, "paid", ""), (1, "99999999.99", None, None)])
    cur.execute("""INSERT INTO weird VALUES
      (1, 'نص عربي', 0x00270A5C, 0xFFD8FFE0000000, b'101', '2025-02-28', '2025-01-02 03:04:05.123456',
       '-838:59:59.000', '{"اسم": "علي", "n": [1, 2.5, null]}', 0.1, 12345678901234567890.0123456789,
       18446744073709551615, 0),
      (2, '', '', '', b'000', '1000-01-01', '9999-12-31 23:59:59.999999', '838:59:58.999', 'null', 1e308,
       -0.0000000001, 0, NULL),
      (3, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL)""")
    cur.execute("INSERT INTO `اسم عربي` VALUES (1, 'x`y'), (2, 'سارة')")
    cur.execute("SET SESSION sql_mode = CONCAT(@@sql_mode, ',NO_AUTO_VALUE_ON_ZERO')")
    cur.execute("INSERT INTO autozero VALUES (0, 'zero'), (40, 'forty')")
    cur.execute("DELETE FROM autozero WHERE id = 40")  # AUTO_INCREMENT counter stays at 41
    cur.execute("SET SESSION sql_mode = DEFAULT")
    cur.execute("CREATE VIEW v_paid AS SELECT o.id, c.name, o.total FROM orders o JOIN customers c "
                "ON c.id = o.customer_id WHERE o.status = 'paid' OR o.status IS NULL")
    cur.execute("CREATE VIEW a_view_on_view AS SELECT name FROM v_paid")  # sorts before the view it reads
    cur.execute("CREATE TRIGGER trg_total BEFORE INSERT ON orders FOR EACH ROW SET NEW.total = IFNULL(NEW.total, 0)")
    cur.execute("CREATE TRIGGER trg_qty BEFORE UPDATE ON a_items FOR EACH ROW BEGIN "
                "IF NEW.qty < 0 THEN SET NEW.qty = 0; END IF; SET NEW.id = OLD.id; END")
    cur.execute("CREATE PROCEDURE p_count(OUT n INT) BEGIN SELECT COUNT(*) INTO n FROM customers; END")
    cur.execute("CREATE FUNCTION f_double(x INT) RETURNS INT DETERMINISTIC RETURN x * 2")
    cur.execute("CREATE EVENT e_cleanup ON SCHEDULE EVERY 1 DAY DISABLE DO DELETE FROM empty_t")


@pytest.fixture
def root(mysql_server):
    r = mysql_server["root"]
    with r.cursor() as cur:
        cur.execute("SET GLOBAL log_bin_trust_function_creators = 1")
    return r


@pytest.fixture
def rich(root):
    name = f"rich{next(_n)}"
    with root.cursor() as cur:
        cur.execute(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        cur.execute(f"USE `{name}`")
        seed_rich(cur)
    yield name
    with root.cursor() as cur:
        cur.execute("SHOW DATABASES")
        for (d,) in cur.fetchall():
            if d == name or d.startswith(name + "_"):
                cur.execute(f"DROP DATABASE `{d}`")


@pytest.fixture
def conn(config):
    s = Session(config).connect()
    yield s
    s.close()


def q(root, sql, params=None):
    with root.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def snapshot(root, db):
    """Everything a restore must reproduce, independent of the database name."""
    tables = [r[0] for r in q(root, "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s "
                                    "AND TABLE_TYPE='BASE TABLE' ORDER BY 1", (db,))]
    out = {"tables": {}, "views": {}}
    for t in tables:
        create = q(root, f"SHOW CREATE TABLE `{db}`.`{t.replace('`', '``')}`")[0][1]
        # a restored column spells out "CHARACTER SET x" before its (identical) COLLATE; columns are compared below
        create = re.sub(r" CHARACTER SET \w+(?= COLLATE)", "", create)
        checksum = q(root, f"CHECKSUM TABLE `{db}`.`{t.replace('`', '``')}`")[0][1]
        out["tables"][t] = (create, checksum)
    for (v,) in q(root, "SELECT TABLE_NAME FROM information_schema.VIEWS WHERE TABLE_SCHEMA=%s ORDER BY 1", (db,)):
        out["views"][v] = q(root, f"SELECT * FROM `{db}`.`{v}` ORDER BY 1")
    out["columns"] = q(root, "SELECT TABLE_NAME, COLUMN_NAME, ORDINAL_POSITION, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, "
                             "EXTRA, CHARACTER_SET_NAME, COLLATION_NAME, GENERATION_EXPRESSION FROM information_schema.COLUMNS "
                             "WHERE TABLE_SCHEMA=%s ORDER BY 1, 3", (db,))
    out["fks"] = q(root, "SELECT CONSTRAINT_NAME, TABLE_NAME, REFERENCED_TABLE_NAME, DELETE_RULE FROM "
                         "information_schema.REFERENTIAL_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=%s ORDER BY 1", (db,))
    out["triggers"] = q(root, "SELECT TRIGGER_NAME, EVENT_MANIPULATION, ACTION_TIMING, ACTION_STATEMENT FROM "
                              "information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=%s ORDER BY 1", (db,))
    out["routines"] = q(root, "SELECT ROUTINE_NAME, ROUTINE_TYPE, ROUTINE_DEFINITION FROM information_schema.ROUTINES "
                              "WHERE ROUTINE_SCHEMA=%s ORDER BY 1", (db,))
    out["events"] = q(root, "SELECT EVENT_NAME, EVENT_DEFINITION, STATUS FROM information_schema.EVENTS "
                            "WHERE EVENT_SCHEMA=%s ORDER BY 1", (db,))
    out["charset"] = q(root, "SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME FROM "
                             "information_schema.SCHEMATA WHERE SCHEMA_NAME=%s", (db,))
    return out


def exists(root, db):
    return bool(q(root, "SELECT 1 FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s", (db,)))


# ---------------------------------------------------------------- Lawh backup round trip
def test_backup_and_restore_reproduce_everything(conn, root, rich, tmp_path):
    before = snapshot(root, rich)
    out = tmp_path / "rich.sql"
    r = dump_database(conn, rich, out)
    assert (r.tables, r.views, r.triggers, r.routines, r.events, r.skipped) == (8, 2, 2, 2, 1, [])
    assert r.rows == 4 + 2 + 2 + 3 + 3 + 2 + 1 and r.size == out.stat().st_size
    assert not list(tmp_path.glob("*.part"))

    info = inspect_file(out)
    assert (info.source, info.complete, info.database) == ("lawh", True, rich)
    assert (info.charset, info.collation) == ("utf8mb4", "utf8mb4_unicode_ci")

    res = restore_file(conn, out, f"{rich}_restored")
    assert res.tables == 8 and res.rows == r.rows and not res.skipped
    after = snapshot(root, f"{rich}_restored")
    assert after == before  # structure (keys, FKs, AUTO_INCREMENT), data, views, triggers, routines, events
    assert snapshot(root, rich) == before  # the original is untouched
    assert q(root, f"SELECT `{rich}_restored`.f_double(21)")[0][0] == 42


def test_file_never_touches_a_database_by_name(conn, rich, tmp_path):
    out = tmp_path / "rich.sql"
    dump_database(conn, rich, out)
    text = out.read_text(encoding="utf-8")
    upper = text.upper()
    for bad in ("\nUSE ", "CREATE DATABASE", "DROP DATABASE", "DROP TABLE", "DEFINER="):
        assert bad not in upper, bad
    assert f"`{rich}`." not in text  # views point at the restored copy, not the original
    assert text.rstrip().splitlines()[-1].startswith(COMPLETE_MARKER)


def test_truncated_file_is_reported_incomplete(conn, rich, tmp_path):
    out = tmp_path / "rich.sql"
    dump_database(conn, rich, out)
    data = out.read_bytes()
    cut = tmp_path / "cut.sql"
    cut.write_bytes(data[: len(data) // 2])
    assert inspect_file(cut).complete is False


def test_cancelled_backup_leaves_no_file(conn, rich, tmp_path):
    stop = threading.Event()
    out = tmp_path / "rich.sql"

    def progress(phase, name, i, n, rows):
        if i >= 2:
            stop.set()

    with pytest.raises(LawhError, match="أُلغيت"):
        dump_database(conn, rich, out, on_progress=progress, cancel=stop)
    assert not out.exists() and not list(tmp_path.glob("*.part"))


# ---------------------------------------------------------------- restore safety
def test_existing_name_is_refused_and_left_alone(conn, root, rich, tmp_path):
    out = tmp_path / "rich.sql"
    dump_database(conn, rich, out)
    before = snapshot(root, rich)
    for name in (rich, rich.upper()):
        with pytest.raises(LawhError, match="بالفعل"):
            restore_file(conn, out, name)
    assert snapshot(root, rich) == before


def test_suggested_names_skip_taken_ones(conn, root, rich):
    assert suggest_name(conn, rich) == f"{rich}_restored"
    with root.cursor() as cur:
        cur.execute(f"CREATE DATABASE `{rich}_restored`")
        cur.execute(f"CREATE DATABASE `{rich}_restored_2`")
    assert suggest_name(conn, rich) == f"{rich}_restored_3"


def test_failed_restore_drops_only_the_new_database(conn, root, rich, tmp_path):
    out = tmp_path / "rich.sql"
    dump_database(conn, rich, out)
    lines = out.read_text(encoding="utf-8").splitlines(keepends=True)
    at = next(i for i, ln in enumerate(lines) if ln.startswith("INSERT INTO `orders`"))
    lines.insert(at, "INSERT INTO `orders` VALUES (this is not sql);\n")
    bad = tmp_path / "bad.sql"
    bad.write_text("".join(lines), encoding="utf-8")
    with pytest.raises(LawhError) as e:
        restore_file(conn, bad, f"{rich}_bad")
    assert f"السطر {at + 1}" in e.value.message and "«orders»" in e.value.message
    assert not exists(root, f"{rich}_bad") and exists(root, rich)


def test_cancelled_restore_drops_the_new_database(conn, root, rich, tmp_path):
    out = tmp_path / "rich.sql"
    dump_database(conn, rich, out)
    stop = threading.Event()
    with pytest.raises(LawhError, match="أُلغي الاسترجاع"):
        restore_file(conn, out, f"{rich}_stop", on_progress=lambda d, t, name: stop.set(), cancel=stop)
    assert not exists(root, f"{rich}_stop")


def test_user_without_create_privilege_gets_a_clear_message(config, root, rich, tmp_path):
    user = f"ro{next(_n)}"
    with root.cursor() as cur:
        cur.execute(f"CREATE USER '{user}'@'%' IDENTIFIED BY 'Pw-12345'")
        cur.execute(f"GRANT SELECT, SHOW VIEW ON `{rich}`.* TO '{user}'@'%'")
    try:
        with Session(ConnectionConfig(host=config.host, port=config.port, user=user, password="Pw-12345")) as s:
            out = tmp_path / "ro.sql"
            r = dump_database(s, rich, out)  # backing up needs read rights only
            assert r.tables == 8 and inspect_file(out).complete
            # MySQL hides triggers/routines/events from this user entirely; the backup says so
            assert r.hidden == ["Triggers", "الإجراءات المخزّنة والدوال", "الأحداث المجدولة (Events)"]
            with pytest.raises(LawhError) as e:
                restore_file(s, out, f"{rich}_ro")
            assert e.value.message == NO_CREATE_PRIVILEGE
        assert not exists(root, f"{rich}_ro")
    finally:
        with root.cursor() as cur:
            cur.execute(f"DROP USER '{user}'@'%'")


# ---------------------------------------------------------------- files from other tools
def mysqldump(server, *args):
    if not Path(MYSQLDUMP).exists():
        pytest.skip("mysqldump.exe not found")
    res = subprocess.run([MYSQLDUMP, "--no-defaults", "-h", server["host"], "-P", str(server["port"]), "-u", "root",
                          "--routines", "--triggers", "--events", "--single-transaction", *args],
                         capture_output=True, timeout=120)
    assert res.returncode == 0, res.stderr.decode(errors="replace")
    return res.stdout


def test_restores_a_mysqldump_file_without_touching_the_original(conn, root, rich, mysql_server, tmp_path):
    before = snapshot(root, rich)
    f = tmp_path / "md.sql"
    f.write_bytes(mysqldump(mysql_server, "--databases", rich))  # has CREATE DATABASE + USE `rich`
    info = inspect_file(f)
    assert (info.source, info.complete, info.database) == ("mysqldump", True, rich)
    res = restore_file(conn, f, f"{rich}_md")
    assert res.skipped.get("use") and res.skipped.get("database") and res.skipped.get("lock")
    restored = snapshot(root, f"{rich}_md")
    assert restored["tables"] == before["tables"] and restored["views"] == before["views"]
    assert restored["triggers"] == before["triggers"] and restored["fks"] == before["fks"]
    assert [r[0] for r in restored["routines"]] == [r[0] for r in before["routines"]]
    assert snapshot(root, rich) == before


def test_file_with_several_databases_is_refused(conn, root, rich, mysql_server, tmp_path):
    with root.cursor() as cur:
        cur.execute(f"CREATE DATABASE `{rich}_other`")
        cur.execute(f"CREATE TABLE `{rich}_other`.t (a INT)")
    f = tmp_path / "two.sql"
    f.write_bytes(mysqldump(mysql_server, "--databases", rich, f"{rich}_other"))
    assert inspect_file(f).multi
    with pytest.raises(LawhError, match="أكثر من قاعدة"):
        restore_file(conn, f, f"{rich}_two")
    assert not exists(root, f"{rich}_two")


PHPMYADMIN = """-- phpMyAdmin SQL Dump
-- version 5.2.1
-- Host: 127.0.0.1
-- Generation Time: Dec 25, 2026 at 10:00 AM
-- Database: `shop`

SET SQL_MODE = "NO_AUTO_VALUE_ON_ZERO";
START TRANSACTION;
SET time_zone = "+00:00";

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET NAMES utf8mb4 */;

CREATE TABLE `items` (
  `id` int(11) NOT NULL,
  `name` varchar(50) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO `items` (`id`, `name`) VALUES
(1, 'شاي; بالنعناع'),
(2, 'it''s');

ALTER TABLE `items`
  ADD PRIMARY KEY (`id`);
COMMIT;

/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
"""


def test_restores_a_phpmyadmin_file(conn, root, rich, tmp_path):
    f = tmp_path / "pma.sql"
    f.write_text(PHPMYADMIN, encoding="utf-8")
    info = inspect_file(f)
    assert (info.source, info.complete, info.database) == ("phpmyadmin", None, "shop")
    res = restore_file(conn, f, f"{rich}_pma")
    assert res.tables == 1 and res.rows == 2
    assert q(root, f"SELECT name FROM `{rich}_pma`.items ORDER BY id") == (("شاي; بالنعناع",), ("it's",))


def test_latin1_file_is_read_like_the_mysql_client(conn, root, rich, tmp_path):
    f = tmp_path / "latin.sql"
    f.write_bytes("/*!40101 SET NAMES latin1 */;\nCREATE TABLE t (a VARCHAR(5) CHARACTER SET utf8mb4);\n"
                  "INSERT INTO t VALUES ('caf\xe9');\n".encode("latin-1"))
    restore_file(conn, f, f"{rich}_latin")
    assert q(root, f"SELECT a FROM `{rich}_latin`.t") == (("café",),)


def test_full_backup_has_no_hidden_kinds(conn, rich, tmp_path):
    assert dump_database(conn, rich, tmp_path / "x.sql").hidden == []


# ---------------------------------------------------------------- Excel export and info
def test_export_whole_database_one_sheet_per_table(conn, rich, tmp_path, monkeypatch):
    monkeypatch.setattr(exporter, "EXCEL_MAX_ROWS", 2)  # force the «name (2)» continuation
    out = tmp_path / "all.xlsx"
    r = export_database(conn, rich, out)
    wb = load_workbook(out)
    assert r.tables == 8 and "v_paid" not in wb.sheetnames
    assert {"customers", "customers (2)", "weird", "weird (2)", "اسم عربي", "empty_t"} <= set(wb.sheetnames)
    assert [c.value for c in wb["customers"][1]] == ["id", "name", "note", "created"]
    assert wb["customers"].max_row == 3 and wb["customers (2)"].max_row == 3  # header + 2 rows each
    assert wb["a_items"]["F1"].value == "secret"  # invisible columns are exported too
    w = {r[0].value: r for r in wb["weird"].iter_rows(min_row=2)} | {r[0].value: r for r in wb["weird (2)"].iter_rows(min_row=2)}
    assert w[2][5].value == "1000-01-01" and w[2][6].value == "9999-12-31 23:59:59.999999"  # outside Excel's dates
    assert not list(tmp_path.glob("*.part"))


def test_long_table_names_get_unique_sheet_titles(conn, root, rich, tmp_path):
    long = "x" * 40
    with root.cursor() as cur:
        cur.execute(f"CREATE TABLE `{rich}`.`{long}a` (id INT)")
        cur.execute(f"CREATE TABLE `{rich}`.`{long}b` (id INT)")
    out = tmp_path / "long.xlsx"
    export_database(conn, rich, out)
    titles = [t for t in load_workbook(out).sheetnames if t.startswith("x")]
    assert len(titles) == 2 and len(set(titles)) == 2 and all(len(t) <= 31 for t in titles)


def test_database_info_and_exact_count(conn, rich):
    info = database_info(conn, rich)
    assert info["table_count"] == 8 and info["view_count"] == 2 and info["charset"] == "utf8mb4"
    names = {t["name"]: t for t in info["tables"]}
    assert names["v_paid"]["is_view"] and names["v_paid"]["rows"] is None
    assert count_rows(conn, rich, "customers") == 4 and count_rows(conn, rich, "empty_t") == 0
    with pytest.raises(LawhError):
        database_info(conn, "no_such_db_here")


def test_deprecation_notices_are_not_reported_but_cut_values_are(conn, root, rich, tmp_path):
    f = tmp_path / "w.sql"
    f.write_text("CREATE TABLE t (a INT(11), s VARCHAR(3));\n"  # int(11): deprecation notice only
                 "INSERT INTO t VALUES (1, 'abc');\n"
                 "INSERT INTO t VALUES (2, 'abcdef');\n", encoding="utf-8")  # cut to 'abc' (non-strict mode)
    res = restore_file(conn, f, f"{rich}_warn")
    assert res.warnings == 1
