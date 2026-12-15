import datetime as dt
from decimal import Decimal

from lawh.app.serialize import key_from_json, to_json, value_from_ui
from lawh.db.schema import Column


def col(data_type="varchar", nullable=True):
    return Column("c", data_type, data_type, nullable, None, False, None)


def test_to_json():
    assert to_json(None) is None and to_json(5) == 5 and to_json(2**60) == str(2**60)
    assert to_json(Decimal("12.50")) == "12.50"
    assert to_json(dt.datetime(2025, 1, 2, 3, 4, 5)) == "2025-01-02 03:04:05"
    assert to_json(dt.date(2025, 1, 2)) == "2025-01-02"
    assert to_json(dt.timedelta(hours=-1)) == "-01:00:00"
    assert to_json(b"\x01\xff") == "0x01ff"
    assert to_json({"b", "a"}) == "a,b"
    assert to_json(float("nan")) == "nan"


def test_empty_cell_becomes_null_only_when_allowed():
    assert value_from_ui(col(nullable=True), "") is None
    assert value_from_ui(col(nullable=False), "") == ""
    assert value_from_ui(col(), "abc") == "abc"


def test_binary_keys_round_trip():
    assert key_from_json(col("varbinary"), "0x01ff") == b"\x01\xff"
    assert key_from_json(col("varchar"), "0x01ff") == "0x01ff"
