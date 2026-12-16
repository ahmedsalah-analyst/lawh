"""Starts a throwaway MySQL server for the whole test run.

It uses the local mysqld.exe with --no-defaults, a temp data directory and a free
port, so the machine's real MySQL service and its data are never touched.
Set LAWH_MYSQLD to point at another mysqld binary.
"""

from __future__ import annotations

import itertools
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pymysql
import pytest

from lawh.db import ConnectionConfig, Session

DEFAULT_MYSQLD = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe"
TEST_USER, TEST_PASSWORD = "lawh_tester", "Lawh-Test-123"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def mysql_server(tmp_path_factory):
    mysqld = os.environ.get("LAWH_MYSQLD") or shutil.which("mysqld") or DEFAULT_MYSQLD
    if not Path(mysqld).exists():
        pytest.skip("mysqld not found; set LAWH_MYSQLD to run integration tests")
    base = tmp_path_factory.mktemp("mysql")
    datadir = base / "data"
    subprocess.run([mysqld, "--no-defaults", "--initialize-insecure", f"--datadir={datadir}"],
                   check=True, capture_output=True, timeout=180)
    port = _free_port()
    log = open(base / "server.log", "wb")
    proc = subprocess.Popen(
        [mysqld, "--no-defaults", f"--datadir={datadir}", f"--port={port}",
         "--bind-address=127.0.0.1", "--mysqlx=OFF", "--console"],
        stdout=log, stderr=subprocess.STDOUT,
    )
    root = None
    deadline = time.time() + 90
    while time.time() < deadline:
        try:
            root = pymysql.connect(host="127.0.0.1", port=port, user="root", password="", autocommit=True)
            break
        except pymysql.err.OperationalError:
            if proc.poll() is not None:
                pytest.fail(f"mysqld exited early; see {base / 'server.log'}")
            time.sleep(0.5)
    else:
        proc.kill()
        pytest.fail("mysqld did not start in time")
    with root.cursor() as cur:
        cur.execute(f"CREATE USER '{TEST_USER}'@'%' IDENTIFIED BY '{TEST_PASSWORD}'")
        cur.execute(f"GRANT ALL PRIVILEGES ON *.* TO '{TEST_USER}'@'%'")
    yield {"host": "127.0.0.1", "port": port, "root": root}
    try:
        with root.cursor() as cur:
            cur.execute("SHUTDOWN")
    except Exception:
        pass
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=30)
    log.close()
    # the data directory is ~180 MB per run and pytest keeps the last 3 runs; server.log stays for debugging
    shutil.rmtree(datadir, ignore_errors=True)


@pytest.fixture
def config(mysql_server) -> ConnectionConfig:
    return ConnectionConfig(host=mysql_server["host"], port=mysql_server["port"],
                            user=TEST_USER, password=TEST_PASSWORD)


_counter = itertools.count()


@pytest.fixture
def db(mysql_server):
    """A fresh database per test, seeded with the tables the legacy bugs were found on."""
    name = f"lawh_t{next(_counter)}"
    root = mysql_server["root"]
    with root.cursor() as cur:
        cur.execute(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4")
        cur.execute(f"USE `{name}`")
        cur.execute("CREATE TABLE emp (id INT PRIMARY KEY, name VARCHAR(50) NOT NULL, salary INT)")
        cur.executemany("INSERT INTO emp VALUES (%s,%s,%s)", [(1, "Ali", 100), (2, "Mona", 200), (3, "Omar", 300)])
        cur.execute("CREATE TABLE dept_emp (dept VARCHAR(20), id INT PRIMARY KEY, name VARCHAR(50))")
        cur.executemany("INSERT INTO dept_emp VALUES (%s,%s,%s)",
                        [("IT", 1, "Ali"), ("IT", 2, "Mona"), ("HR", 3, "Omar")])
        cur.execute("CREATE TABLE codes (code VARCHAR(20) PRIMARY KEY, label VARCHAR(50))")
        cur.executemany("INSERT INTO codes VALUES (%s,%s)",
                        [("007", "bond"), ("O'Brien", "irish"), ("x' OR '1'='1", "evil"), ("7", "seven")])
        cur.execute("CREATE TABLE nokey (a INT, b VARCHAR(10))")
        cur.execute("INSERT INTO nokey VALUES (1,'x'),(1,'x')")
        cur.execute("CREATE TABLE auto (id INT AUTO_INCREMENT PRIMARY KEY, note VARCHAR(20) DEFAULT 'new')")
        cur.execute("CREATE TABLE `ar` (`الرقم` INT PRIMARY KEY, `الاسم` VARCHAR(50))")
        cur.execute("INSERT INTO `ar` VALUES (1, 'أحمد'), (2, 'سارة')")
    yield name
    with root.cursor() as cur:
        cur.execute(f"DROP DATABASE `{name}`")


@pytest.fixture
def session(config, db):
    s = Session(ConnectionConfig(host=config.host, port=config.port, user=config.user,
                                 password=config.password, database=db)).connect()
    yield s
    s.close()


@pytest.fixture
def scalar(session):
    """scalar(sql, params) -> first column of first row, via the test's session."""
    def run(sql: str, params=None):
        with session.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchone()[0]
    return run
