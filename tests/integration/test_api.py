"""The JS bridge: every call returns {ok, data} or {ok: False, error} and never raises."""

import pytest

from lawh.app.api import Api
from lawh.profiles import ProfileStore

from .conftest import TEST_PASSWORD, TEST_USER

pytestmark = pytest.mark.integration


@pytest.fixture
def api(tmp_path, kr):
    return Api(ProfileStore(tmp_path / "connections.json", service="Lawh-test"))


@pytest.fixture
def form(mysql_server):
    return {"name": "اختبار", "host": mysql_server["host"], "port": str(mysql_server["port"]),
            "user": TEST_USER, "password": TEST_PASSWORD, "ssl": False, "remember": True}


def ok(res):
    assert res["ok"], res.get("error")
    return res["data"]


def test_wrong_password_returns_arabic_error_not_exception(api, form):
    res = api.connect({**form, "password": "nope"})
    assert res == {"ok": False, "error": {"message": "اسم المستخدم أو كلمة المرور غير صحيحة.",
                                          "details": res["error"]["details"], "code": 1045}}


def test_bad_port_text(api, form):
    res = api.connect({**form, "port": "abc"})
    assert not res["ok"] and "المنفذ" in res["error"]["message"]


def test_calls_before_connect_fail_cleanly(api):
    res = api.list_databases()
    assert not res["ok"] and "اتصل" in res["error"]["message"]


def test_connect_remembers_profile_and_password_in_keyring(api, form, kr, db):
    data = ok(api.connect(form))
    assert db in data["databases"] and data["label"] == "اختبار"
    profiles = ok(api.list_profiles())
    assert profiles[0]["has_password"] and profiles[0]["name"] == "اختبار"
    assert TEST_PASSWORD not in api._profiles.path.read_text(encoding="utf-8")
    # reconnect using the saved password (empty password field)
    ok(api.connect({**form, "profile_id": profiles[0]["id"], "password": ""}))


def test_test_connection(api, form):
    data = ok(api.test_connection(form))
    assert data["encrypted"] is False and data["server"].startswith("8.")
    assert ok(api.test_connection({**form, "ssl": True}))["encrypted"] is True


@pytest.fixture
def connected(api, form, db):
    ok(api.connect(form))
    return api


def test_open_table_meta(connected, db):
    meta = ok(connected.open_table(db, "dept_emp"))
    assert meta["editable"] and meta["primary_key"] == ["id"]
    assert [c["field"] for c in meta["columns"]] == ["c0", "c1", "c2"]
    assert meta["columns"][1]["pk"] and meta["columns"][0]["kind"] == "نص"
    ro = ok(connected.open_table(db, "nokey"))
    assert not ro["editable"] and "مفتاح أساسي" in ro["readonly_reason"]


def test_fetch_page_with_tabulator_params(connected, db):
    ok(connected.open_table(db, "emp"))
    data = ok(connected.fetch_page({"db": db, "table": "emp", "page": 1, "size": 2, "search": "",
                                    "filters": [{"field": "c1", "value": "o"}],
                                    "sort": [{"field": "c2", "dir": "desc"}]}))
    assert data["last_row"] == 2 and data["last_page"] == 1
    assert [r["c1"] for r in data["data"]] == ["Omar", "Mona"]
    assert data["data"][0]["__key"] == {"id": 3}


def test_save_changes_round_trip(connected, db):
    ok(connected.open_table(db, "emp"))
    res = ok(connected.save_changes({
        "db": db, "table": "emp",
        "updates": [{"key": {"id": 1}, "values": {"salary": "150"}}, {"key": {"id": 2}, "values": {"salary": ""}}],
        "inserts": [{"id": "10", "name": "New", "salary": ""}],
        "deletes": [{"id": 3}],
    }))
    assert res == {"updated": 2, "inserted": 1, "deleted": 1}
    rows = ok(connected.fetch_page({"db": db, "table": "emp", "page": 1, "size": 100}))["data"]
    assert {r["c0"]: r["c2"] for r in rows} == {1: 150, 2: None, 10: None}  # "" -> NULL


def test_emptied_not_null_text_cell_is_saved_as_empty_text(connected, db):
    ok(connected.open_table(db, "emp"))
    ok(connected.save_changes({"db": db, "table": "emp", "updates": [{"key": {"id": 1}, "values": {"name": ""}}]}))
    rows = ok(connected.fetch_page({"db": db, "table": "emp", "page": 1, "size": 100, "search": "", "filters": [],
                                    "sort": []}))["data"]
    assert next(r for r in rows if r["c0"] == 1)["c1"] == ""  # NOT NULL column: "" kept, not NULL


def test_save_error_is_returned_with_code(connected, db):
    ok(connected.open_table(db, "emp"))
    res = connected.save_changes({"db": db, "table": "emp", "updates": [{"key": {"id": 3}, "values": {"id": "1"}}]})
    assert not res["ok"] and res["error"]["code"] == 1062


def test_run_sql_confirmation_flow(connected, db):
    ok(connected.use_database(db))
    res = connected.run_sql("DELETE FROM emp")
    assert not res["ok"] and res["error"]["warnings"][0]["kind"] == "delete_all"
    data = ok(connected.run_sql("DELETE FROM emp", True))
    assert data["results"][0]["affected"] == 3 and data["database"] == db


def test_run_sql_results_are_json_safe(connected, db):
    ok(connected.use_database(db))
    data = ok(connected.run_sql("SELECT 1.50 AS d, NOW() AS t, CAST(18446744073709551615 AS UNSIGNED) AS big"))
    row = data["results"][0]["rows"][0]
    assert row[0] == "1.50" and isinstance(row[1], str) and row[2] == "18446744073709551615"


def test_import_and_export_through_api(connected, db, make_xlsx, tmp_path):
    path = make_xlsx([["Name", "ID"], ["Zed", 40]])
    ok(connected.open_table(db, "emp"))
    prev = ok(connected.import_preview(str(path), None, db, "emp"))
    assert prev["mapping"] == {"Name": "name", "ID": "id"} and prev["new_table_name"] == "data"
    assert prev["kinds"] == ["نص", "عدد صحيح"]
    r = ok(connected.import_run({"path": str(path), "sheet": prev["sheet"], "mode": "append", "db": db,
                                 "table": "emp", "mapping": prev["mapping"]}))
    assert r["inserted"] == 1
    out = tmp_path / "emp.csv"
    r = ok(connected.export_run({"db": db, "table": "emp", "path": str(out), "fmt": "csv", "scope": "filtered",
                                 "search": "zed", "filters": [], "sort": []}))
    assert r["rows"] == 1 and "Zed" in out.read_text(encoding="utf-8-sig")


def test_unsaved_flag(connected):
    ok(connected.set_unsaved(3))
    assert connected._has_unsaved()
    ok(connected.set_unsaved(0))
    assert not connected._has_unsaved()
