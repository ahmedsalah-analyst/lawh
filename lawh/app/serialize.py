"""Convert database values to JSON for the UI, and UI values back for writes."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from typing import Any

from ..db.schema import Column

JS_SAFE_INT = 2**53
BINARY_TYPES = frozenset({"binary", "varbinary", "blob", "tinyblob", "mediumblob", "longblob"})


def to_json(v: Any) -> Any:
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, int):
        return v if abs(v) < JS_SAFE_INT else str(v)
    if isinstance(v, float):
        return v if math.isfinite(v) else str(v)
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ", timespec="microseconds" if v.microsecond else "seconds")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):  # MySQL TIME
        secs = int(v.total_seconds())
        sign, secs = ("-", -secs) if secs < 0 else ("", secs)
        return f"{sign}{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex()
    if isinstance(v, (set, frozenset)):
        return ",".join(sorted(v))
    return str(v)


def key_from_json(col: Column, v: Any) -> Any:
    """Primary-key values come back from the UI as JSON; binary keys need their bytes back."""
    if col.data_type in BINARY_TYPES and isinstance(v, str) and v.startswith("0x"):
        try:
            return bytes.fromhex(v[2:])
        except ValueError:
            return v
    return v


def value_from_ui(col: Column, v: Any) -> Any:
    """A value typed into a cell. An emptied cell becomes NULL when the column allows it."""
    if v is None:
        return None
    if isinstance(v, str) and v == "":
        return None if col.nullable else ""
    if col.data_type in BINARY_TYPES and isinstance(v, str) and v.startswith("0x"):
        try:
            return bytes.fromhex(v[2:])
        except ValueError:
            return v
    return v


KIND_LABELS = {
    "int": "عدد", "tinyint": "عدد", "smallint": "عدد", "mediumint": "عدد", "bigint": "عدد",
    "decimal": "عدد عشري", "float": "عدد عشري", "double": "عدد عشري",
    "date": "تاريخ", "datetime": "تاريخ ووقت", "timestamp": "تاريخ ووقت", "time": "وقت", "year": "سنة",
    "char": "نص", "varchar": "نص", "text": "نص طويل", "tinytext": "نص", "mediumtext": "نص طويل",
    "longtext": "نص طويل", "json": "JSON", "enum": "اختيار", "set": "اختيارات",
    "bit": "بت", "binary": "بيانات ثنائية", "varbinary": "بيانات ثنائية", "blob": "بيانات ثنائية",
    "tinyblob": "بيانات ثنائية", "mediumblob": "بيانات ثنائية", "longblob": "بيانات ثنائية",
}


def kind_label(col: Column) -> str:
    return KIND_LABELS.get(col.data_type, col.data_type)
