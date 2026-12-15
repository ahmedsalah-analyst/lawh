import datetime as dt

import pytest

from lawh.errors import LawhError
from lawh.transfer.excel_reader import iter_rows, normalize_headers, preview


def test_headers_trimmed_blank_and_duplicates():
    assert normalize_headers([" name ", None, "Name", "x", None, None]) == ["name", "عمود 2", "Name_2", "x"]


def test_preview_basic(make_xlsx):
    p = preview(make_xlsx([["الاسم", "العمر"], ["علي", 30], ["سارة", 25]]))
    assert p.headers == ["الاسم", "العمر"]
    assert p.total_rows == 2 and p.sample[0] == ["علي", 30]
    assert p.kinds() == ["text", "int"] and p.sql_types() == ["VARCHAR(255)", "INT"]
    assert p.sheet == "بيانات"


def test_empty_rows_skipped_and_empty_strings_are_null(make_xlsx):
    path = make_xlsx([["a", "b"], [1, ""], [None, None], [2, "x"]])
    assert list(iter_rows(path)) == [(2, [1, None]), (4, [2, "x"])]


def test_cells_beyond_header_are_ignored(make_xlsx):
    path = make_xlsx([["a"], [1, "extra"]])
    assert list(iter_rows(path)) == [(2, [1])]


@pytest.mark.parametrize("values,kind,sql", [
    ([1, 2, None], "int", "INT"),
    ([1, 3_000_000_000], "bigint", "BIGINT"),
    ([1, 2.5], "float", "DOUBLE"),
    ([True, False], "bool", "TINYINT(1)"),
    ([dt.datetime(2025, 1, 1), dt.datetime(2025, 2, 1)], "date", "DATE"),
    ([dt.datetime(2025, 1, 1, 10, 30), None], "datetime", "DATETIME"),
    ([1, "abc"], "text", "VARCHAR(255)"),
    (["x" * 300], "text", "TEXT"),
    ([None, None], "text", "VARCHAR(255)"),
])
def test_type_inference(make_xlsx, values, kind, sql):
    p = preview(make_xlsx([["c"]] + [[v] for v in values]))
    assert p.kinds() == [kind] and p.sql_types() == [sql]


def test_many_text_columns_fall_back_to_text_type(make_xlsx):
    header = [f"c{i}" for i in range(80)]
    p = preview(make_xlsx([header, ["v"] * 80]))
    assert set(p.sql_types()) == {"TEXT"}


def test_choose_sheet(make_xlsx):
    path = make_xlsx([["a"], [1]], extra_sheets={"Sheet2": [["b"], [2], [3]]})
    p = preview(path, "Sheet2")
    assert p.sheet_names == ["بيانات", "Sheet2"] and p.headers == ["b"] and p.total_rows == 2
    with pytest.raises(LawhError):
        preview(path, "nope")


def test_old_xls_rejected_with_advice(tmp_path):
    f = tmp_path / "old.xls"
    f.write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(LawhError) as e:
        preview(f)
    assert "xlsx" in e.value.message


def test_corrupt_file(tmp_path):
    f = tmp_path / "bad.xlsx"
    f.write_text("not a zip")
    with pytest.raises(LawhError) as e:
        preview(f)
    assert "تالف" in e.value.message


def test_missing_file(tmp_path):
    with pytest.raises(LawhError) as e:
        preview(tmp_path / "nope.xlsx")
    assert "غير موجود" in e.value.message


def test_empty_sheet(make_xlsx):
    with pytest.raises(LawhError):
        preview(make_xlsx([]))
