import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError
from openpyxl import Workbook


class MemoryKeyring(KeyringBackend):
    """Stand-in for Windows Credential Manager so tests never touch the real one."""
    priority = 1

    def __init__(self):
        self.data = {}

    def get_password(self, service, username):
        return self.data.get((service, username))

    def set_password(self, service, username, password):
        self.data[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.data:
            raise PasswordDeleteError()
        del self.data[(service, username)]


@pytest.fixture
def kr():
    previous = keyring.get_keyring()
    mem = MemoryKeyring()
    keyring.set_keyring(mem)
    yield mem
    keyring.set_keyring(previous)


@pytest.fixture
def make_xlsx(tmp_path):
    """make_xlsx([header, row, ...], name="f.xlsx", extra_sheets=None) -> path"""
    def make(rows, name="data.xlsx", extra_sheets=None):
        wb = Workbook()
        ws = wb.active
        ws.title = "بيانات"
        for r in rows:
            ws.append(r)
        for title, srows in (extra_sheets or {}).items():
            s = wb.create_sheet(title)
            for r in srows:
                s.append(r)
        path = tmp_path / name
        wb.save(path)
        return path
    return make
