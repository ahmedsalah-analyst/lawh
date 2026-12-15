import logging

import pymysql

from lawh.errors import LawhError, translate
from lawh.logging_setup import RedactFilter, redact, setup_logging


def test_known_code_gets_arabic_message():
    err = translate(pymysql.err.OperationalError(1045, "Access denied for user 'x'"))
    assert err.code == 1045
    assert err.message == "اسم المستخدم أو كلمة المرور غير صحيحة."
    assert "Access denied" in err.details


def test_unknown_code_gets_generic_message_and_keeps_details():
    err = translate(pymysql.err.InternalError(9999, "weird"))
    assert err.message == "حدث خطأ في قاعدة البيانات."
    assert err.details == "9999: weird"


def test_secure_connection_required_maps_to_ssl_hint():
    err = translate(pymysql.err.OperationalError(2061, "Authentication requires secure connection."))
    assert "اتصال مشفّر" in err.message


def test_os_error_maps_to_cannot_reach_server():
    assert translate(ConnectionRefusedError("refused")).code == 2003


def test_lawh_error_passes_through():
    e = LawhError("x")
    assert translate(e) is e


def test_redact_variants():
    for text in ["password=hunter2", "Password: hunter2", "{'password': 'hunter2'}", 'pwd="hunter2"']:
        assert "hunter2" not in redact(text), text


def test_filter_redacts_formatted_args():
    rec = logging.LogRecord("lawh", logging.INFO, __file__, 1, "connecting password=%s", ("hunter2",), None)
    RedactFilter().filter(rec)
    assert "hunter2" not in rec.getMessage()


def test_log_file_written_under_lawh_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LAWH_HOME", str(tmp_path))
    path = setup_logging()
    logging.getLogger("lawh.test").info("hello password=hunter2")
    for h in logging.getLogger("lawh").handlers:
        h.flush()
    text = path.read_text(encoding="utf-8")
    assert path.parent == tmp_path / "logs"
    assert "hello" in text and "hunter2" not in text
    for h in list(logging.getLogger("lawh").handlers):
        h.close()
        logging.getLogger("lawh").removeHandler(h)
