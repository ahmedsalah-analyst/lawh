import csv
import datetime as dt
import os

import pytest
from openpyxl import load_workbook

from lawh.db.schema import describe_table
from lawh.errors import LawhError
from lawh.transfer import exporter
from lawh.transfer.excel_reader import preview
from lawh.transfer.exporter import export_table
from lawh.transfer.importer import ImportPlan, run_import

pytestmark = pytest.mark.integration


@pytest.fixture
def mixed(session, db):
    with session.transaction() as cur:
        cur.execute("""CREATE TABLE mixed (
            id INT PRIMARY KEY, txt VARCHAR(50), amount DECIMAL(22,4), big BIGINT UNSIGNED,
            t TIME, d DATETIME, bin VARBINARY(4))""")
        cur.executemany("INSERT INTO mixed VALUES (%s,%s,%s,%s,%s,%s,%s)", [
            (1, "=1+1", "12.5000", 2**60, "10:20:30", dt.datetime(2025, 3, 1, 8, 0), b"\x01\xff"),
            (2, "عربي", "1234567890123456.7891", 5, None, None, None),
            (3, None, None, None, "-01:00:00", None, None),
        ])
    return describe_table(session, db, "mixed")


def read_xlsx(path):
    ws = load_workbook(path)[load_workbook(path).sheetnames[0]]
    return ws, [[c.value for c in row] for row in ws.iter_rows()]


def test_xlsx_whole_table(session, mixed, tmp_path):
    out = tmp_path / "m.xlsx"
    r = export_table(session, mixed, out)
    ws, rows = read_xlsx(out)
    assert r.rows == 3 and rows[0] == ["id", "txt", "amount", "big", "t", "d", "bin"]
    assert ws.sheet_view.rightToLeft and ws.freeze_panes == "A2"
    assert ws["B2"].value == "=1+1" and ws["B2"].data_type == "s"  # not a formula
    assert rows[1][2] == 12.5 and rows[1][3] == str(2**60)  # big int keeps every digit
    assert rows[2][2] == "1234567890123456.7891"  # >15 digits kept as text
    assert rows[1][4] == "10:20:30" and rows[3][4] == "-01:00:00" and rows[1][6] == "0x01ff"
    assert rows[1][5] == dt.datetime(2025, 3, 1, 8, 0)
    assert not list(tmp_path.glob("*.part"))


def test_csv_has_bom_arabic_and_formula_guard(session, mixed, tmp_path):
    out = tmp_path / "m.csv"
    export_table(session, mixed, out, fmt="csv")
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
    assert rows[1][1] == "'=1+1" and rows[2][1] == "عربي" and rows[3][1] == ""
    assert rows[1][5] == "2025-03-01 08:00:00"


def test_filtered_scope_and_sort(session, db, tmp_path):
    info = describe_table(session, db, "emp")
    out = tmp_path / "f.xlsx"
    r = export_table(session, info, out, scope="filtered", search="o", sort_column="salary", sort_desc=True)
    _, rows = read_xlsx(out)
    assert r.rows == 2 and [row[1] for row in rows[1:]] == ["Omar", "Mona"]
    r = export_table(session, info, out, scope="all", search="o")  # search ignored for "all"
    assert r.rows == 3


def test_excel_row_limit_suggests_csv(session, db, tmp_path, monkeypatch):
    monkeypatch.setattr(exporter, "EXCEL_MAX_ROWS", 2)
    with pytest.raises(LawhError) as e:
        export_table(session, describe_table(session, db, "emp"), tmp_path / "x.xlsx")
    assert "CSV" in e.value.message
    export_table(session, describe_table(session, db, "emp"), tmp_path / "x.csv", fmt="csv")


def test_file_open_in_excel_message(session, db, tmp_path, monkeypatch):
    def locked(*a):
        raise PermissionError(13, "The process cannot access the file")
    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(LawhError) as e:
        export_table(session, describe_table(session, db, "emp"), tmp_path / "x.xlsx")
    assert "مفتوح في برنامج آخر" in e.value.message
    assert not list(tmp_path.glob("*.part"))


def test_round_trip_export_then_import(session, db, tmp_path, scalar):
    info = describe_table(session, db, "ar")
    out = tmp_path / "ar.xlsx"
    export_table(session, info, out)
    p = preview(out)
    run_import(session, ImportPlan(p, "new_table", db, "ar_copy", {h: h for h in p.headers}, add_id_column=False))
    assert scalar("SELECT GROUP_CONCAT(`الاسم` ORDER BY `الرقم`) FROM ar_copy") == "أحمد,سارة"


def test_progress_and_clone_session(session, db, tmp_path):
    with session.transaction() as cur:
        cur.execute("CREATE TABLE many (id INT PRIMARY KEY)")
        cur.executemany("INSERT INTO many VALUES (%s)", [(i,) for i in range(4500)])
    seen = []
    with session.clone() as other:
        export_table(other, describe_table(other, db, "many"), tmp_path / "many.csv", fmt="csv",
                     on_progress=lambda d, t: seen.append(d))
    assert seen == [2000, 4000, 4500]
    assert session.connected
