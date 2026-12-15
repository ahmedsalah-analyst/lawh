"""Excel import, including regressions for the legacy import bugs T7a-T7f."""

import datetime as dt

import pytest

from lawh.db.schema import describe_table, list_tables
from lawh.errors import LawhError
from lawh.transfer.excel_reader import preview
from lawh.transfer.importer import ImportPlan, run_import, suggest_mapping, suggest_table_name

pytestmark = pytest.mark.integration


def tables(session, db):
    return {t.name for t in list_tables(session, db)}


def append_plan(session, db, path, table="emp", mapping=None):
    p = preview(path)
    return ImportPlan(p, "append", db, table, mapping or suggest_mapping(p.headers, describe_table(session, db, table)))


def test_T7a_empty_cells_become_null(session, db, make_xlsx, scalar):
    path = make_xlsx([["id", "name", "salary"], [10, "A", None], [11, "B", 5]])
    r = run_import(session, append_plan(session, db, path))
    assert r.inserted == 2 and not r.created_table
    assert scalar("SELECT salary IS NULL FROM emp WHERE id = 10") == 1


def test_T7b_columns_matched_by_name_not_position(session, db, make_xlsx, scalar):
    before = tables(session, db)
    path = make_xlsx([["Salary", "NAME", "id"], [7, "Zed", 20]])  # different order and case
    run_import(session, append_plan(session, db, path))
    assert tables(session, db) == before  # no surprise table
    assert scalar("SELECT name FROM emp WHERE id = 20") == "Zed"


def test_T7c_failure_inserts_nothing_and_names_the_row(session, db, make_xlsx, scalar):
    rows = [["id", "name", "salary"]] + [[100 + i, f"n{i}", i] for i in range(1200)]
    rows[700][0] = 1  # duplicate of an existing key, Excel row 701, in the second batch
    with pytest.raises(LawhError) as e:
        run_import(session, append_plan(session, db, make_xlsx(rows)))
    assert e.value.code == 1062 and "الصف رقم 701" in e.value.message
    assert scalar("SELECT COUNT(*) FROM emp") == 3


def test_T7e_new_table_with_blank_dates(session, db, make_xlsx, scalar):
    path = make_xlsx([["d", "v"], [dt.datetime(2025, 1, 1, 9, 30), 1], [None, 2]])
    p = preview(path)
    plan = ImportPlan(p, "new_table", db, "visits", {"d": "d", "v": "v"})
    r = run_import(session, plan)
    assert r.created_table and r.inserted == 2 and r.id_column == "id"
    assert scalar("SELECT COUNT(*) FROM visits WHERE d IS NULL") == 1
    info = describe_table(session, db, "visits")
    assert info.editable and info.primary_key == ("id",)  # editable in Lawh


def test_T7f_suggested_names_never_collide(session, db):
    assert suggest_table_name(session, db, "emp") == "emp_2"
    assert suggest_table_name(session, db, "fresh") == "fresh"


def test_failed_new_table_import_leaves_no_table(session, db, make_xlsx):
    before = tables(session, db)
    path = make_xlsx([["n"], [1], ["x" * 300]])  # mixed -> text column... force failure below
    p = preview(path)
    p.stats[0].max_len = 10  # pretend short text so VARCHAR(255) is chosen, then a long value fails
    plan = ImportPlan(p, "new_table", db, "broken", {"n": "n"})
    with pytest.raises(LawhError) as e:
        run_import(session, plan)
    assert e.value.code == 1406 and "الصف رقم 3" in e.value.message
    assert tables(session, db) == before


def test_existing_name_for_new_table_rejected(session, db, make_xlsx):
    p = preview(make_xlsx([["a"], [1]]))
    with pytest.raises(LawhError) as e:
        run_import(session, ImportPlan(p, "new_table", db, "emp", {"a": "a"}))
    assert e.value.code == 1050


def test_required_column_must_be_mapped(session, db, make_xlsx, scalar):
    path = make_xlsx([["id", "salary"], [50, 1]])  # emp.name is NOT NULL without default
    with pytest.raises(LawhError) as e:
        run_import(session, append_plan(session, db, path))
    assert "name" in e.value.message
    assert scalar("SELECT COUNT(*) FROM emp") == 3


def test_skip_column_and_duplicate_target(session, db, make_xlsx, scalar):
    path = make_xlsx([["id", "name", "notes"], [60, "S", "ignored"]])
    run_import(session, append_plan(session, db, path, mapping={"id": "id", "name": "name", "notes": None}))
    assert scalar("SELECT name FROM emp WHERE id = 60") == "S"
    with pytest.raises(LawhError):
        run_import(session, append_plan(session, db, path, mapping={"id": "id", "name": "name", "notes": "NAME"}))


def test_text_into_number_column_names_the_row(session, db, make_xlsx):
    path = make_xlsx([["id", "name", "salary"], [70, "a", 1], [71, "b", "abc"]])
    with pytest.raises(LawhError) as e:
        run_import(session, append_plan(session, db, path))
    assert "الصف رقم 3" in e.value.message and e.value.code == 1366


def test_arabic_headers_new_table_and_mixed_column(session, db, make_xlsx, scalar):
    path = make_xlsx([["الاسم", "الهاتف"], ["علي", "0100"], ["سارة", 1234]])
    p = preview(path)
    run_import(session, ImportPlan(p, "new_table", db, "عملاء", {"الاسم": "الاسم", "الهاتف": "الهاتف"}))
    assert scalar("SELECT `الهاتف` FROM `عملاء` WHERE `الاسم` = 'سارة'") == "1234"
    assert scalar("SELECT `الهاتف` FROM `عملاء` WHERE `الاسم` = 'علي'") == "0100"


def test_id_column_renamed_when_file_has_id(session, db, make_xlsx):
    p = preview(make_xlsx([["id", "v"], [5, 1]]))
    r = run_import(session, ImportPlan(p, "new_table", db, "with_id", {"id": "id", "v": "v"}))
    assert r.id_column == "lawh_id"


def test_progress_callback(session, db, make_xlsx):
    rows = [["id", "name"]] + [[1000 + i, "x"] for i in range(1100)]
    seen = []
    run_import(session, append_plan(session, db, make_xlsx(rows)), on_progress=lambda d, t: seen.append((d, t)))
    assert seen == [(500, 1100), (1000, 1100), (1100, 1100)]
