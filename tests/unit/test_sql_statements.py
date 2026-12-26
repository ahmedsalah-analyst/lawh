import datetime as dt
from decimal import Decimal

from lawh.transfer.sqldump import literal, strip_definer
from lawh.transfer.sqlrestore import classify, iter_statements, validate_name

import pytest
from lawh.errors import LawhError


def split(text):
    return [s for s, _ in iter_statements(iter(text.splitlines(keepends=True)))]


def test_semicolons_inside_quotes_and_comments_do_not_split():
    sql = ("INSERT INTO t VALUES ('a;b', \"c;d\", `e;f`);\n"
           "-- a comment; with semicolon\n"
           "# another; one\n"
           "/* block; comment */ SELECT 2;\n")
    assert split(sql) == ["INSERT INTO t VALUES ('a;b', \"c;d\", `e;f`)", "SELECT 2"]


def test_escaped_and_doubled_quotes():
    sql = "INSERT INTO t VALUES ('it\\'s;', 'O''Brien;', 'back\\\\');SELECT 1;"
    assert split(sql) == ["INSERT INTO t VALUES ('it\\'s;', 'O''Brien;', 'back\\\\')", "SELECT 1"]


def test_multiline_string_keeps_newlines():
    sql = "INSERT INTO t VALUES ('line1;\nline2');\nSELECT 3;\n"
    assert split(sql) == ["INSERT INTO t VALUES ('line1;\nline2')", "SELECT 3"]


def test_delimiter_command_and_bodies_with_semicolons():
    sql = ("DELIMITER ;;\n"
           "CREATE TRIGGER x BEFORE INSERT ON t FOR EACH ROW BEGIN SET NEW.a = 1; SET NEW.b = 2; END ;;\n"
           "DELIMITER $$\n"
           "CREATE PROCEDURE p() BEGIN SELECT 1; END$$\n"
           "delimiter //\n"
           "CREATE FUNCTION f() RETURNS INT RETURN 1//\n"
           "DELIMITER ;\n"
           "SELECT 4;\n")
    out = split(sql)
    assert out == ["CREATE TRIGGER x BEFORE INSERT ON t FOR EACH ROW BEGIN SET NEW.a = 1; SET NEW.b = 2; END",
                   "CREATE PROCEDURE p() BEGIN SELECT 1; END",
                   "CREATE FUNCTION f() RETURNS INT RETURN 1",
                   "SELECT 4"]


def test_conditional_comments_are_kept_plain_comments_dropped():
    out = split("/*!40101 SET NAMES utf8mb4 */;\n/* just a note */\nDELIMITER ;;\nSELECT 1;;\n")
    assert out == ["/*!40101 SET NAMES utf8mb4 */", "SELECT 1"]


def test_double_dash_without_space_is_not_a_comment():
    assert split("SELECT 5--1;\n") == ["SELECT 5--1"]


def test_last_statement_without_delimiter():
    assert split("SELECT 1;\nCOMMIT") == ["SELECT 1", "COMMIT"]


def test_line_numbers():
    pairs = list(iter_statements(iter("\n\nSELECT 1;\n\nSELECT\n2;".splitlines(keepends=True))))
    assert [ln for _, ln in pairs] == [3, 5]


def test_classify_skips_database_switches():
    assert classify("USE `shop`") == "use"
    assert classify("CREATE DATABASE /*!32312 IF NOT EXISTS*/ `shop`") == "database"
    assert classify("/*!40000 DROP DATABASE IF EXISTS `shop`*/") == "database"
    assert classify("DROP SCHEMA x") == "database"
    assert classify("LOCK TABLES `t` WRITE") == "lock"
    assert classify("UNLOCK TABLES") == "lock"
    assert classify("SET @@GLOBAL.GTID_PURGED=/*!80000 '+'*/ 'x'") == "global"
    assert classify("SET @@SESSION.SQL_LOG_BIN= 0") == "global"
    assert classify("CREATE TABLE t (a INT)") is None
    assert classify("DROP TABLE IF EXISTS `t`") is None
    assert classify("SET NAMES utf8mb4") is None


def test_literals():
    assert literal(None) == "NULL"
    assert literal("O'Brien\\") == "'O\\'Brien\\\\'"
    assert literal("سطر\nجديد") == "'سطر\\nجديد'"
    assert literal(b"\x00'") == "0x0027" and literal(b"") == "''"
    assert literal(Decimal("12.50")) == "12.50" and literal(0.1) == "0.1"
    assert literal(dt.datetime(2025, 1, 2, 3, 4, 5, 6)) == "'2025-01-02 03:04:05.000006'"
    assert literal(dt.date(2025, 1, 2)) == "'2025-01-02'"
    assert literal(dt.timedelta(hours=-838, minutes=-59, seconds=-59)) == "'-838:59:59'"
    assert literal(dt.timedelta(seconds=1, microseconds=500000)) == "'00:00:01.500000'"
    assert literal({"b", "a"}) == "'a,b'"


def test_strip_definer():
    assert strip_definer("CREATE ALGORITHM=UNDEFINED DEFINER=`root`@`localhost` SQL SECURITY DEFINER VIEW `v` AS select 1") \
        == "CREATE ALGORITHM=UNDEFINED SQL SECURITY DEFINER VIEW `v` AS select 1"
    assert strip_definer("/*!50003 CREATE*/ /*!50017 DEFINER=`a`@`%`*/ /*!50003 TRIGGER t") \
        == "/*!50003 CREATE*/ /*!50017*/ /*!50003 TRIGGER t"
    assert strip_definer("CREATE DEFINER='u'@'h' PROCEDURE p()") == "CREATE PROCEDURE p()"


def test_validate_name():
    assert validate_name("  shop_restored ") == "shop_restored"
    assert validate_name("نسخة_المحل") == "نسخة_المحل"
    for bad in ("", "a.b", "a/b", "a`b", "x" * 65):
        with pytest.raises(LawhError):
            validate_name(bad)
