"""Regression tests for the cell-editing bugs found in v0.1-legacy (T2-T5)."""

import pytest

from lawh.db.edit import ChangeSet, RowUpdate, apply_changes
from lawh.db.schema import describe_table
from lawh.errors import LawhError, ReadOnlyTableError, RowChangedError

pytestmark = pytest.mark.integration


def edit(session, db, table, key, values):
    return apply_changes(session, describe_table(session, db, table),
                         ChangeSet(updates=[RowUpdate(key, values)]))


def test_T2_successful_edit_is_reported_and_persisted(session, db, scalar):
    r = edit(session, db, "emp", {"id": 1}, {"salary": 150})
    assert r.updated == 1
    assert scalar("SELECT salary FROM emp WHERE id = 1") == 150


def test_T3_injection_in_key_value_changes_only_that_row(session, db, scalar):
    edit(session, db, "codes", {"code": "x' OR '1'='1"}, {"label": "PWNED"})
    assert scalar("SELECT COUNT(*) FROM codes WHERE label = 'PWNED'") == 1


def test_T3b_key_with_apostrophe(session, db, scalar):
    edit(session, db, "codes", {"code": "O'Brien"}, {"label": "ok"})
    assert scalar("SELECT label FROM codes WHERE code = %s", ("O'Brien",)) == "ok"


def test_T5_leading_zeros_key_hits_exact_row(session, db, scalar):
    edit(session, db, "codes", {"code": "007"}, {"label": "james"})
    assert scalar("SELECT label FROM codes WHERE code = '007'") == "james"
    assert scalar("SELECT label FROM codes WHERE code = '7'") == "seven"


def test_T4_first_column_not_key_edits_one_row(session, db, scalar):
    edit(session, db, "dept_emp", {"id": 2}, {"name": "Mona2"})
    assert scalar("SELECT COUNT(*) FROM dept_emp WHERE name = 'Mona2'") == 1


def test_table_without_primary_key_is_read_only(session, db, scalar):
    with pytest.raises(ReadOnlyTableError):
        edit(session, db, "nokey", {"a": 1}, {"b": "y"})
    assert scalar("SELECT COUNT(*) FROM nokey WHERE b = 'y'") == 0


def test_batch_is_all_or_nothing(session, db, scalar):
    info = describe_table(session, db, "emp")
    changes = ChangeSet(updates=[RowUpdate({"id": 1}, {"salary": 999}),
                                 RowUpdate({"id": 2}, {"name": None})])  # NOT NULL -> fails
    with pytest.raises(LawhError) as e:
        apply_changes(session, info, changes)
    assert e.value.code == 1048 and "فارغ" in e.value.message
    assert scalar("SELECT salary FROM emp WHERE id = 1") == 100


def test_row_deleted_meanwhile_rolls_back(session, db, scalar):
    info = describe_table(session, db, "emp")
    with session.transaction() as cur:
        cur.execute("DELETE FROM emp WHERE id = 3")
    with pytest.raises(RowChangedError):
        apply_changes(session, info, ChangeSet(updates=[RowUpdate({"id": 1}, {"salary": 1}),
                                                        RowUpdate({"id": 3}, {"salary": 1})]))
    assert scalar("SELECT salary FROM emp WHERE id = 1") == 100


def test_saving_unchanged_value_is_not_an_error(session, db):
    # FOUND_ROWS: an UPDATE that matches but changes nothing still counts as 1
    assert edit(session, db, "emp", {"id": 1}, {"salary": 100}).updated == 1


def test_insert_and_delete_rows(session, db, scalar):
    info = describe_table(session, db, "auto")
    r = apply_changes(session, info, ChangeSet(inserts=[{}, {"note": "hello"}]))
    assert r.inserted == 2 and r.inserted_ids == [1, 2]
    assert scalar("SELECT note FROM auto WHERE id = 1") == "new"
    r = apply_changes(session, info, ChangeSet(deletes=[{"id": 1}]))
    assert r.deleted == 1 and scalar("SELECT COUNT(*) FROM auto") == 1


def test_editing_the_key_itself(session, db, scalar):
    edit(session, db, "emp", {"id": 3}, {"id": 30})
    assert scalar("SELECT name FROM emp WHERE id = 30") == "Omar"


def test_duplicate_key_message(session, db):
    with pytest.raises(LawhError) as e:
        edit(session, db, "emp", {"id": 3}, {"id": 1})
    assert e.value.code == 1062


def test_incomplete_key_rejected(session, db):
    with pytest.raises(LawhError):
        edit(session, db, "emp", {"name": "Ali"}, {"salary": 1})


def test_arabic_columns(session, db, scalar):
    edit(session, db, "ar", {"الرقم": 1}, {"الاسم": "أحمد صلاح"})
    assert scalar("SELECT `الاسم` FROM ar WHERE `الرقم` = 1") == "أحمد صلاح"
