import pytest

from lawh.db.browse import PageRequest, fetch_page
from lawh.db.schema import describe_table
from lawh.errors import LawhError

pytestmark = pytest.mark.integration


@pytest.fixture
def big(session, db):
    with session.transaction() as cur:
        cur.execute("CREATE TABLE big (id INT PRIMARY KEY AUTO_INCREMENT, a VARCHAR(40), b INT)")
        cur.executemany("INSERT INTO big (a, b) VALUES (%s, %s)",
                        [(f"row-{i}" if i % 10 else f"special_{i}%", i % 7) for i in range(1, 2501)])
    return describe_table(session, db, "big")


def test_T8_pages_are_limited_on_server(session, big):
    p = fetch_page(session, big, PageRequest(page=1, page_size=100))
    assert len(p.rows) == 100 and p.total == 2500 and p.page_count == 25
    assert p.rows[0][0] == 1


def test_last_and_out_of_range_page_is_clamped(session, big):
    p = fetch_page(session, big, PageRequest(page=99, page_size=100))
    assert p.page == 25 and p.rows[-1][0] == 2500


def test_search_runs_on_whole_table(session, big):
    p = fetch_page(session, big, PageRequest(search="row-2499"))
    assert p.total == 1 and p.rows[0][1] == "row-2499"


def test_search_treats_wildcards_literally(session, big):
    # "_" and "%" in user text must not act as LIKE wildcards
    assert fetch_page(session, big, PageRequest(search="special_10%")).total == 1
    assert fetch_page(session, big, PageRequest(search="%")).total == 250


def test_column_filters_combine_with_search(session, big):
    p = fetch_page(session, big, PageRequest(filters={"b": "3"}, search="row-1"))
    assert p.total > 0 and all(r[2] == 3 and "row-1" in r[1] for r in p.rows)


def test_sort_desc_with_stable_tiebreak(session, big):
    p = fetch_page(session, big, PageRequest(sort_column="b", sort_desc=True, page_size=5))
    assert [r[2] for r in p.rows] == [6] * 5
    assert [r[0] for r in p.rows] == sorted(r[0] for r in p.rows)


def test_unknown_column_rejected(session, big):
    with pytest.raises(LawhError):
        fetch_page(session, big, PageRequest(sort_column="id`; DROP TABLE big; --"))
    with pytest.raises(LawhError):
        fetch_page(session, big, PageRequest(filters={"nope": "x"}))


def test_arabic_names_and_values(session, db):
    info = describe_table(session, db, "ar")
    p = fetch_page(session, info, PageRequest(search="سارة"))
    assert p.columns == ["الرقم", "الاسم"] and p.rows == [(2, "سارة")]


def test_page_size_bounds(session, big):
    with pytest.raises(LawhError):
        fetch_page(session, big, PageRequest(page_size=0))
