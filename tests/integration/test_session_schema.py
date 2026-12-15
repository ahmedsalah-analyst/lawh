import dataclasses

import pytest

from lawh.db import ConnectionConfig, Session
from lawh.db.schema import describe_table, list_databases, list_tables
from lawh.errors import LawhError

pytestmark = pytest.mark.integration


def test_T1_wrong_password_gives_arabic_error(config):
    bad = dataclasses.replace(config, password="wrong")
    with pytest.raises(LawhError) as e:
        Session(bad).connect()
    assert e.value.code == 1045
    assert e.value.message == "اسم المستخدم أو كلمة المرور غير صحيحة."


def test_unreachable_port_gives_arabic_error(config):
    bad = dataclasses.replace(config, port=1, connect_timeout=3)
    with pytest.raises(LawhError) as e:
        Session(bad).connect()
    assert e.value.code == 2003


def test_custom_port_works(config):
    # the legacy app had no port field and could only reach 3306
    assert config.port != 3306
    with Session(config) as s:
        assert s.connected


def test_ssl_option_encrypts_connection(config):
    with Session(dataclasses.replace(config, ssl=True)) as s:
        assert s.is_encrypted()
    with Session(config) as s:
        assert not s.is_encrypted()


def test_invalid_port_rejected_before_connecting():
    with pytest.raises(LawhError):
        Session(ConnectionConfig(port=70000)).connect()


def test_reconnect_restores_selected_database(session, db):
    with session.cursor() as cur:
        cur.execute("SELECT CONNECTION_ID()")
        cid = cur.fetchone()[0]
    killer = Session(dataclasses.replace(session.config, database=None)).connect()
    with killer.cursor() as cur:
        cur.execute(f"KILL {cid}")
    killer.close()
    with session.cursor() as cur:  # ping(reconnect=True) happens here
        cur.execute("SELECT DATABASE()")
        assert cur.fetchone()[0] == db


def test_list_databases_hides_system(session, db):
    names = list_databases(session)
    assert db in names
    assert "mysql" not in names and "information_schema" not in names
    assert "mysql" in list_databases(session, include_system=True)


def test_list_tables(session, db):
    names = {t.name for t in list_tables(session, db)}
    assert {"emp", "dept_emp", "codes", "nokey", "auto", "ar"} <= names


def test_T4_primary_key_is_read_not_assumed(session, db):
    info = describe_table(session, db, "dept_emp")
    assert info.column_names[0] == "dept"
    assert info.primary_key == ("id",)


def test_table_without_key_is_not_editable(session, db):
    assert not describe_table(session, db, "nokey").editable


def test_missing_table(session, db):
    with pytest.raises(LawhError) as e:
        describe_table(session, db, "nope")
    assert e.value.code == 1146


def test_use_database_and_unknown_database(session, db):
    session.use_database(db)
    assert session.database == db
    with pytest.raises(LawhError) as e:
        session.use_database("does_not_exist")
    assert e.value.code == 1049
