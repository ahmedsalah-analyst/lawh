import pytest

from lawh.sql_text import analyze, escape_like, quote_ident, split_statements


def kinds(sql):
    return [w.kind for w in analyze(split_statements(sql))]


class TestQuoteIdent:
    def test_plain(self):
        assert quote_ident("emp") == "`emp`"

    def test_backtick_is_doubled(self):
        assert quote_ident("a`b") == "`a``b`"

    def test_arabic(self):
        assert quote_ident("الاسم") == "`الاسم`"

    @pytest.mark.parametrize("bad", ["", None, "a\x00b"])
    def test_rejects_invalid(self, bad):
        with pytest.raises(ValueError):
            quote_ident(bad)


def test_escape_like():
    assert escape_like("50%_off!") == "50!%!_off!!"


class TestSplit:
    def test_two_statements(self):
        assert [o for o, _ in split_statements("SELECT 1; SELECT 2;")] == ["SELECT 1", "SELECT 2"]

    def test_semicolon_inside_string_and_comment(self):
        stmts = split_statements("SELECT 'a;b' -- x;y\n; /* ; */ SELECT 2")
        assert len(stmts) == 2
        assert stmts[0][0].startswith("SELECT 'a;b'")

    def test_masked_hides_string_contents(self):
        (_, masked), = split_statements("UPDATE t SET note = 'where'")
        assert "where" not in masked.lower()

    def test_escaped_and_doubled_quotes(self):
        assert len(split_statements(r"SELECT 'it\'s;' ; SELECT 'O''Brien;'")) == 2

    def test_empty(self):
        assert split_statements("  ;  -- only a comment\n ;") == []


class TestAnalyze:
    @pytest.mark.parametrize("sql,expected", [
        ("UPDATE emp SET salary = 0", ["update_all"]),
        ("update emp set salary = 0 where id = 1", []),
        ("DELETE FROM emp", ["delete_all"]),
        ("DELETE FROM emp WHERE id = 3", []),
        ("DROP TABLE emp", ["drop"]),
        ("drop database shop", ["drop"]),
        ("TRUNCATE TABLE emp", ["truncate"]),
        ("ALTER TABLE emp DROP COLUMN salary", ["drop"]),
        ("ALTER TABLE emp ADD COLUMN x INT", []),
        ("SELECT * FROM emp", []),
        ("INSERT INTO emp VALUES (9,'z',1)", []),
        ("UPDATE t SET note = 'has where in text'", ["update_all"]),
        ("/* hi */ DELETE FROM emp -- where id=1", ["delete_all"]),
        ("SELECT 1; DROP TABLE a; UPDATE b SET c=1", ["drop", "update_all"]),
    ])
    def test_kinds(self, sql, expected):
        assert kinds(sql) == expected

    def test_messages_are_arabic(self):
        (w,) = analyze(split_statements("DROP TABLE emp"))
        assert "الجدول" in w.message and w.statement == "DROP TABLE emp"
