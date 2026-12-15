"""Pure helpers for SQL text: identifier quoting, LIKE escaping, statement splitting
and detection of statements that need the user's confirmation."""

from __future__ import annotations

import re

from .errors import SqlWarning

LIKE_ESCAPE = "!"


def quote_ident(name: str) -> str:
    """Quote a MySQL identifier (table/column/database name) safely."""
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError(f"invalid identifier: {name!r}")
    return "`" + name.replace("`", "``") + "`"


def escape_like(text: str) -> str:
    """Escape user text for ``LIKE ... ESCAPE '!'`` so % and _ match literally."""
    return (
        text.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
        .replace("%", LIKE_ESCAPE + "%")
        .replace("_", LIKE_ESCAPE + "_")
    )


def contains_pattern(text: str) -> str:
    return f"%{escape_like(text)}%"


def split_statements(sql: str) -> list[tuple[str, str]]:
    """Split a script on ``;`` outside strings and comments.

    Returns ``(original, masked)`` pairs. ``masked`` has comments removed and the
    contents of string literals and quoted identifiers blanked, so keyword checks
    are not fooled by text such as ``'... where ...'``.
    """
    out: list[tuple[str, str]] = []
    orig: list[str] = []
    mask: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if c in "'\"`":
            j = i + 1
            while j < n:
                if sql[j] == "\\" and c != "`":
                    j += 2
                    continue
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:  # doubled quote
                        j += 2
                        continue
                    break
                j += 1
            j = min(j, n - 1)
            orig.append(sql[i : j + 1])
            mask.append(c + " " * (j - i - 1) + c if j > i else c)
            i = j + 1
        elif c == "#" or (c == "-" and nxt == "-" and (i + 2 >= n or sql[i + 2] in " \t\r\n")):
            j = sql.find("\n", i)
            j = n if j == -1 else j
            orig.append(sql[i:j])
            mask.append(" ")
            i = j
        elif c == "/" and nxt == "*":
            j = sql.find("*/", i + 2)
            j = n if j == -1 else j + 2
            orig.append(sql[i:j])
            mask.append(" ")
            i = j
        elif c == ";":
            _flush(out, orig, mask)
            orig, mask = [], []
            i += 1
        else:
            orig.append(c)
            mask.append(c)
            i += 1
    _flush(out, orig, mask)
    return out


def _flush(out, orig, mask):
    o, m = "".join(orig).strip(), "".join(mask).strip()
    if m:
        out.append((o, m))


_WORD = re.compile(r"[A-Za-z_]+")
_WHERE = re.compile(r"\bWHERE\b", re.IGNORECASE)
_DROP_OBJECTS = {
    "TABLE": "الجدول",
    "DATABASE": "قاعدة البيانات",
    "SCHEMA": "قاعدة البيانات",
    "VIEW": "العرض",
    "INDEX": "الفهرس",
    "COLUMN": "العمود",
}


def analyze(statements: list[tuple[str, str]]) -> list[SqlWarning]:
    """Return a warning for each statement that would change or delete many rows."""
    warnings: list[SqlWarning] = []
    for original, masked in statements:
        words = [w.upper() for w in _WORD.findall(masked)[:3]]
        if not words:
            continue
        head = words[0]
        preview = original if len(original) <= 200 else original[:197] + "..."
        if head == "UPDATE" and not _WHERE.search(masked):
            warnings.append(SqlWarning("update_all", "سيعدّل هذا الأمر كل صفوف الجدول لأنه بدون شرط WHERE.", preview))
        elif head == "DELETE" and not _WHERE.search(masked):
            warnings.append(SqlWarning("delete_all", "سيحذف هذا الأمر كل صفوف الجدول لأنه بدون شرط WHERE.", preview))
        elif head == "DROP":
            obj = next((_DROP_OBJECTS[w] for w in words[1:] if w in _DROP_OBJECTS), "هذا العنصر")
            warnings.append(SqlWarning("drop", f"سيحذف هذا الأمر {obj} نهائياً، ولا يمكن التراجع عنه.", preview))
        elif head == "ALTER" and re.search(r"\bDROP\b", masked, re.IGNORECASE):
            warnings.append(SqlWarning("drop", "سيحذف هذا الأمر جزءاً من بنية الجدول وبياناته نهائياً.", preview))
        elif head == "TRUNCATE":
            warnings.append(SqlWarning("truncate", "سيفرغ هذا الأمر الجدول من كل صفوفه نهائياً.", preview))
    return warnings
