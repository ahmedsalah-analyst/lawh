"""Regression tests for the SQL window bugs found in v0.1-legacy (T6, T6b, T6c)."""

import dataclasses

import pytest

from lawh.db import Session
from lawh.db.sql_runner import run_sql
from lawh.errors import ConfirmationRequired, LawhError

pytestmark = pytest.mark.integration


def test_T6_insert_runs_and_persists(session, scalar):
    (r,) = run_sql(session, "INSERT INTO emp VALUES (9, 'Zed', 1)")
    assert not r.is_query and r.affected == 1
    assert scalar("SELECT name FROM emp WHERE id = 9") == "Zed"


def test_select_returns_columns_and_rows(session):
    (r,) = run_sql(session, "SELECT id, name FROM emp ORDER BY id")
    assert r.columns == ["id", "name"] and r.rows[0] == (1, "Ali")


def test_T6c_empty_result_still_has_columns(session):
    (r,) = run_sql(session, "SELECT * FROM emp WHERE id = -1")
    assert r.is_query and r.columns == ["id", "name", "salary"] and r.rows == []


def test_T6b_no_database_selected_gives_clear_error(config, db):
    with Session(dataclasses.replace(config, database=None)) as s:
        with pytest.raises(LawhError) as e:
            run_sql(s, "SELECT * FROM emp")
        assert e.value.code == 1046
        (r,) = run_sql(s, f"SELECT COUNT(*) FROM `{db}`.emp")  # qualified names work
        assert r.rows == [(3,)]


def test_use_statement_updates_current_database(config, db):
    with Session(dataclasses.replace(config, database=None)) as s:
        run_sql(s, f"USE `{db}`")
        assert s.database == db


def test_multiple_statements(session):
    results = run_sql(session, "UPDATE emp SET salary = 1 WHERE id = 1; SELECT salary FROM emp WHERE id = 1;")
    assert [r.is_query for r in results] == [False, True]
    assert results[1].rows == [(1,)]


def test_dangerous_statement_needs_confirmation(session, scalar):
    with pytest.raises(ConfirmationRequired) as e:
        run_sql(session, "DELETE FROM emp")
    assert [w.kind for w in e.value.warnings] == ["delete_all"]
    assert scalar("SELECT COUNT(*) FROM emp") == 3
    run_sql(session, "DELETE FROM emp", confirmed=True)
    assert scalar("SELECT COUNT(*) FROM emp") == 0


def test_failure_rolls_back_earlier_statements(session, scalar):
    with pytest.raises(LawhError) as e:
        run_sql(session, "UPDATE emp SET salary = 5 WHERE id = 1; INSERT INTO emp VALUES (1, 'dup', 0)")
    assert e.value.code == 1062
    assert scalar("SELECT salary FROM emp WHERE id = 1") == 100


def test_syntax_error_message(session):
    with pytest.raises(LawhError) as e:
        run_sql(session, "SELEC * FROM emp")
    assert e.value.code == 1064 and e.value.message == "صياغة أمر SQL غير صحيحة."


def test_large_result_is_capped_and_connection_stays_usable(session):
    _, r = run_sql(session, "SET SESSION cte_max_recursion_depth = 10000; "
                            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 5000) "
                            "SELECT i FROM n", max_rows=1000)
    assert len(r.rows) == 1000 and r.truncated
    (r2,) = run_sql(session, "SELECT 42")
    assert r2.rows == [(42,)]


def test_percent_sign_in_sql_is_not_treated_as_parameter(session):
    (r,) = run_sql(session, "SELECT '100%' AS pct, COUNT(*) FROM emp WHERE name LIKE 'A%'")
    assert r.rows == [("100%", 1)]


def test_empty_sql(session):
    with pytest.raises(LawhError):
        run_sql(session, "  -- nothing\n")
