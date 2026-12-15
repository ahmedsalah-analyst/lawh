import json

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from lawh.profiles import Profile, ProfileStore


class MemoryKeyring(KeyringBackend):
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
def store(tmp_path, kr):
    return ProfileStore(tmp_path / "connections.json", service="Lawh-test")


def test_password_goes_to_keyring_not_file(store, kr):
    p = store.save(Profile(name="خادم الشركة", host="10.0.0.5", user="ahmed"), password="s3cret")
    assert "s3cret" not in store.path.read_text(encoding="utf-8")
    assert store.get_password(p.id) == "s3cret"
    assert store.get(p.id).name == "خادم الشركة"


def test_update_keeps_password_when_none(store):
    p = store.save(Profile(name="a"), password="pw")
    p.port = 3307
    store.save(p)
    assert store.get(p.id).port == 3307
    assert store.get_password(p.id) == "pw"
    assert len(store.list()) == 1


def test_delete_removes_password(store, kr):
    p = store.save(Profile(name="a"), password="pw")
    store.delete(p.id)
    assert store.list() == [] and kr.data == {}


def test_broken_file_is_set_aside(store):
    store.path.write_text("{not json", encoding="utf-8")
    assert store.list() == []
    assert store.path.with_suffix(".broken.json").exists()


def test_unknown_fields_from_newer_version_are_ignored(store):
    store.path.write_text(json.dumps({"connections": [{"name": "a", "id": "1", "color": "red"}]}), encoding="utf-8")
    assert store.list()[0].name == "a"


def test_name_required(store):
    from lawh.errors import LawhError
    with pytest.raises(LawhError):
        store.save(Profile(name="  "))
