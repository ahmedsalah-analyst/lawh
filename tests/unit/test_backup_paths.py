import datetime as dt

import pytest

from lawh import backup_paths as bp
from lawh.transfer.sqldump import COMPLETE_MARKER, HEADER_FIRST_LINE


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LAWH_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def make(conn, db, created, kind="manual", complete=True, name=None):
    folder = bp.db_folder(conn, db)
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / (name or f"{db}_{created.replace(':', '').replace(' ', '_')}.sql")
    body = (f"{HEADER_FIRST_LINE}\n-- Database: {db}\n-- Created: {created}\n-- Kind: {kind}\n\nSELECT 1;\n"
            + (f"{COMPLETE_MARKER}: 1 tables\n" if complete else ""))
    f.write_text(body, encoding="utf-8")
    return f


def test_default_root_and_custom_folder(home, tmp_path):
    assert bp.backup_root() == home / bp.ROOT_NAME
    bp.update_settings(backup_dir=str(tmp_path / "elsewhere"))
    assert bp.backup_root() == tmp_path / "elsewhere"
    bp.update_settings(backup_dir=None)
    assert bp.backup_root() == home / bp.ROOT_NAME


def test_folder_names_are_safe_for_windows():
    assert bp.safe_folder('root@10.0.0.5:3306') == "root@10.0.0.5_3306"
    assert bp.safe_folder('a<b>c|d?.') == "a_b_c_d_"
    assert bp.safe_folder("   ") == "بدون اسم"


def test_paths_never_overwrite(home):
    now = dt.datetime(2026, 12, 25, 14, 30)
    first = bp.new_backup_path("خادم", "shop", now)
    assert first.name == "shop_2026-12-25_1430.sql" and first.parent.name == "shop"
    first.parent.mkdir(parents=True)
    first.write_text("x")
    assert bp.new_backup_path("خادم", "shop", now).name == "shop_2026-12-25_1430_2.sql"
    folder = bp.new_all_folder("خادم", now)
    assert folder.parent.name == bp.ALL_FOLDER and folder.name == "2026-12-25_1430"
    folder.mkdir(parents=True)
    assert bp.new_all_folder("خادم", now).name == "2026-12-25_1430_2"


def test_history_reads_headers_newest_first(home):
    make("c", "shop", "2026-12-20 10:00:00", "manual")
    make("c", "shop", "2026-12-24 10:00:00", "auto")
    make("c", "shop", "2026-12-22 10:00:00", "manual", complete=False)
    make("c", "hr", "2026-12-23 10:00:00", "all")
    other = bp.db_folder("c", "shop") / "from_mysqldump.sql"
    other.write_text("-- MySQL dump 10.13\n...\n-- Dump completed on 2026-12-01\n", encoding="utf-8")
    items = [b for b in bp.list_backups("c") if b.kind != "other"]  # the mysqldump file is dated by its mtime
    assert [b.database for b in items] == ["shop", "hr", "shop", "shop"]
    assert [b.kind for b in items] == ["auto", "all", "manual", "manual"]
    assert items[2].complete is False
    mysqldump = [b for b in bp.list_backups("c") if b.kind == "other"]
    assert len(mysqldump) == 1 and mysqldump[0].complete is True and mysqldump[0].database == "shop"
    assert [b.created[:10] for b in bp.list_backups("c", "shop") if b.kind != "other"] == \
        ["2026-12-24", "2026-12-22", "2026-12-20"]
    assert bp.list_backups("someone else") == []


def test_prune_keeps_newest_automatic_and_never_manual(home):
    for day in range(1, 15):
        make("c", "shop", f"2026-12-{day:02d} 09:00:00", "auto")
    make("c", "shop", "2026-11-01 09:00:00", "manual")
    removed = bp.prune_auto("c", "shop", keep=10)
    left = bp.list_backups("c", "shop")
    assert len(removed) == 4
    assert [b.created[:10] for b in left if b.kind == "auto"][-1] == "2026-12-05"
    assert any(b.kind == "manual" for b in left)


def test_is_due():
    now = dt.datetime(2026, 12, 25, 18, 0)
    assert bp.is_due(None, "daily", now)
    assert not bp.is_due("2026-12-25 08:00:00", "daily", now)
    assert bp.is_due("2026-12-24 23:59:59", "daily", now)
    assert not bp.is_due("2026-12-19 18:00:01", "weekly", now)
    assert bp.is_due("2026-12-18 18:00:00", "weekly", now)


def test_due_databases_use_settings_and_history(home):
    now = dt.datetime(2026, 12, 25, 18, 0)
    assert bp.due_databases("c", "p1", ["shop", "hr"], now) == []  # nothing set up
    bp.set_auto_config("p1", ["shop", "hr", "gone"], "daily")
    make("c", "shop", "2026-12-25 09:00:00", "manual")  # any kind of backup today counts
    make("c", "hr", "2026-12-25 09:00:00", "auto", complete=False)  # an incomplete one does not
    assert bp.due_databases("c", "p1", ["shop", "HR"], now) == ["HR"]
    assert bp.due_databases("c", None, ["shop", "hr"], now) == []


def test_pending_flag_and_keep_count(home):
    assert not bp.is_pending("p1")
    bp.set_pending("p1", True)
    assert bp.is_pending("p1") and not bp.is_pending("p2")
    bp.set_pending("p1", False)
    assert not bp.is_pending("p1")
    assert bp.keep_count() == 10
    bp.update_settings(auto_keep=3)
    assert bp.keep_count() == 3


def test_inside_root(home, tmp_path):
    f = make("c", "shop", "2026-12-25 09:00:00")
    assert bp.inside_root(f)
    assert not bp.inside_root(tmp_path / "other.sql")
