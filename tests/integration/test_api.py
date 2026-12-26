"""The JS bridge: every call returns {ok, data} or {ok: False, error} and never raises."""

from pathlib import Path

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


# ---------------------------------------------------------------- database ⋮ menu
@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LAWH_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def test_backup_goes_to_the_fixed_folder_and_restores_as_a_new_database(api, form, db, home, mysql_server):
    ok(api.connect(form))
    target = ok(api.backup_target(db))
    path = target["path"]
    assert "لوح - نسخ احتياطية" in path and f"\اختبار\{db}\{db}_" in path and path.endswith(".sql")
    events = []
    api._emit = lambda e, p: events.append((e, p))
    r = ok(api.backup_run({"db": db, "path": path}))
    assert r["tables"] == 6 and r["rows"] == 3 + 3 + 4 + 2 + 2 and r["size"] > 0 and r["folder"] in path
    assert any(e == "job" and p["kind"] == "backup" for e, p in events)
    assert ok(api.backup_target(db))["path"] != path  # the next backup never overwrites this one

    info = ok(api.restore_inspect(path, db))
    assert info["complete"] is True and info["source"] == "lawh" and info["suggested"] == f"{db}_restored"
    res = ok(api.restore_run({"path": path, "name": info["suggested"]}))
    assert res["database"] == f"{db}_restored" and res["tables"] == 6
    assert f"{db}_restored" in ok(api.list_databases())
    taken = api.restore_run({"path": path, "name": db})
    assert not taken["ok"] and "بالفعل" in taken["error"]["message"]
    with mysql_server["root"].cursor() as cur:
        cur.execute(f"DROP DATABASE `{db}_restored`")


def test_only_one_long_job_at_a_time(api, form, db, home):
    ok(api.connect(form))
    assert api._transfer_lock.acquire()
    try:
        res = api.backup_run({"db": db, "path": str(home / "x.sql")})
        assert not res["ok"] and "عملية أخرى" in res["error"]["message"]
    finally:
        api._transfer_lock.release()
    assert api.job_running() is None


def test_info_and_exact_count(api, form, db):
    ok(api.connect(form))
    info = ok(api.db_info(db))
    assert info["table_count"] == 6 and {t["name"] for t in info["tables"]} >= {"emp", "codes", "ar"}
    assert ok(api.count_rows(db, "codes")) == 4


# ---------------------------------------------------------------- م2: backup all, history, automatic backups
def test_backup_all_one_file_each_in_a_dated_folder(api, form, db, home):
    ok(api.connect(form))
    r = ok(api.backup_all_run({"dbs": [db, "no_such_db_xyz"]}))
    assert [i["db"] for i in r["items"]] == [db] and r["failed"][0]["db"] == "no_such_db_xyz"
    files = list(Path(r["folder"]).glob("*.sql"))
    assert [f.name for f in files] == [f"{db}.sql"] and Path(r["folder"]).parent.name == "كل القواعد"
    hist = ok(api.list_backups(db))["items"]
    assert hist[0]["kind"] == "all" and hist[0]["complete"] is True and hist[0]["database"] == db


def test_cancelled_backup_all_keeps_nothing(api, form, db, home, mysql_server):
    ok(api.connect(form))
    with mysql_server["root"].cursor() as cur:
        cur.execute(f"CREATE DATABASE `{db}_b`")
        cur.execute(f"CREATE TABLE `{db}_b`.t (a INT)")
    try:
        def emit(event, p):
            if event == "job" and p.get("db_index") == 2:
                api._cancel.set()
        api._emit = emit
        res = api.backup_all_run({"dbs": [db, f"{db}_b"]})
        assert not res["ok"] and "أُلغيت" in res["error"]["message"]
        assert ok(api.list_backups())["items"] == []
    finally:
        with mysql_server["root"].cursor() as cur:
            cur.execute(f"DROP DATABASE `{db}_b`")


def test_automatic_backup_runs_when_due_and_cleans_up(api, form, db, home):
    data = ok(api.connect(form))  # form has remember=True, so this is a saved connection
    assert data["profile_id"] and data["auto_pending"] is False
    assert ok(api.auto_due()) == []
    s = ok(api.save_backup_settings({"keep": 2, "auto": {"dbs": [db], "every": "daily"}}))
    assert s["auto"] == {"dbs": [db], "every": "daily"} and s["keep"] == 2 and s["profile_saved"]
    assert ok(api.auto_due()) == [db]
    r = ok(api.auto_backup_run())
    assert [d["db"] for d in r["done"]] == [db] and not r["cancelled"]
    assert ok(api.auto_due()) == []  # done for today
    assert ok(api.list_backups(db))["items"][0]["kind"] == "auto"


def test_skipped_automatic_backup_runs_after_next_connect(api, form, db, home, tmp_path, kr):
    data = ok(api.connect(form))
    ok(api.save_backup_settings({"keep": 10, "auto": {"dbs": [db], "every": "weekly"}}))
    ok(api.skip_auto_backup())  # e.g. «skip and close» at close time
    again = Api(ProfileStore(tmp_path / "connections.json", service="Lawh-test"))
    assert ok(again.connect({**form, "profile_id": data["profile_id"]}))["auto_pending"] is True

    def emit(event, p):  # cancel the retry as soon as it starts: still pending
        if event == "job":
            again._cancel.set()
    again._emit = emit
    assert ok(again.auto_backup_run())["cancelled"] is True
    again._emit = lambda e, p: None
    assert ok(again.auto_backup_run())["done"]
    third = Api(ProfileStore(tmp_path / "connections.json", service="Lawh-test"))
    assert ok(third.connect({**form, "profile_id": data["profile_id"]}))["auto_pending"] is False


def test_automatic_backup_needs_a_saved_connection(api, form, db, home):
    ok(api.connect({**form, "remember": False}))
    res = api.save_backup_settings({"keep": 10, "auto": {"dbs": [db], "every": "daily"}})
    assert not res["ok"] and "احفظ هذا الاتصال" in res["error"]["message"]
    assert ok(api.auto_due()) == []


def test_delete_backup_only_inside_the_backup_folder(api, form, db, home, tmp_path):
    ok(api.connect(form))
    path = ok(api.backup_target(db))["path"]
    ok(api.backup_run({"db": db, "path": path}))
    outside = tmp_path / "keep.sql"
    outside.write_text("SELECT 1;")
    assert not api.delete_backup(str(outside))["ok"] and outside.exists()
    ok(api.delete_backup(path))
    assert not Path(path).exists() and ok(api.list_backups(db))["items"] == []


def test_skip_pressed_before_the_close_backup_starts_still_stops_it(api, form, db, home):
    ok(api.connect(form))
    ok(api.save_backup_settings({"keep": 10, "auto": {"dbs": [db], "every": "daily"}}))
    ok(api.skip_close_backup())  # pressed before auto_backup_run reached the server
    r = ok(api.auto_backup_run())
    assert r["cancelled"] and not r["done"] and ok(api.list_backups(db))["items"] == []
    assert api.due_backups() == [db]  # still due: retried after the next connect
