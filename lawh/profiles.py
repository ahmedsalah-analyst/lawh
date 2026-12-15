"""Saved connections. Settings live in connections.json; passwords live only in
Windows Credential Manager (via keyring), never in a file."""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from .errors import LawhError
from .paths import app_dir

log = logging.getLogger("lawh.profiles")
KEYRING_SERVICE = "Lawh"


@dataclass
class Profile:
    name: str
    host: str = "localhost"
    port: int = 3306
    user: str = "root"
    ssl: bool = False
    last_database: str | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


class ProfileStore:
    def __init__(self, path: Path | None = None, service: str = KEYRING_SERVICE):
        self.path = path or app_dir() / "connections.json"
        self.service = service

    # ---- file
    def _read(self) -> list[Profile]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            known = set(Profile.__dataclass_fields__)
            return [Profile(**{k: v for k, v in p.items() if k in known}) for p in data.get("connections", [])]
        except (ValueError, TypeError) as exc:
            backup = self.path.with_suffix(".broken.json")
            os.replace(self.path, backup)
            log.warning("connections file unreadable (%s); moved to %s", type(exc).__name__, backup.name)
            return []

    def _write(self, profiles: list[Profile]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "connections": [asdict(p) for p in profiles]},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- API
    def list(self) -> list[Profile]:
        return self._read()

    def get(self, profile_id: str) -> Profile:
        for p in self._read():
            if p.id == profile_id:
                return p
        raise LawhError("هذا الاتصال المحفوظ لم يعد موجوداً.")

    def save(self, profile: Profile, password: str | None = None) -> Profile:
        """Insert or update. password=None keeps the stored one; "" removes it."""
        if not profile.name.strip():
            raise LawhError("اكتب اسماً للاتصال.")
        profiles = [p for p in self._read() if p.id != profile.id]
        profiles.append(profile)
        self._write(profiles)
        if password is not None:
            self._set_password(profile.id, password)
        return profile

    def delete(self, profile_id: str) -> None:
        self._write([p for p in self._read() if p.id != profile_id])
        self._set_password(profile_id, "")

    def get_password(self, profile_id: str) -> str | None:
        try:
            return keyring.get_password(self.service, profile_id)
        except KeyringError as exc:
            log.warning("keyring read failed: %s", type(exc).__name__)
            return None

    def _set_password(self, profile_id: str, password: str) -> None:
        try:
            if password:
                keyring.set_password(self.service, profile_id, password)
            else:
                try:
                    keyring.delete_password(self.service, profile_id)
                except PasswordDeleteError:
                    pass
        except KeyringError as exc:
            raise LawhError("تعذّر حفظ كلمة المرور في مدير بيانات الاعتماد في Windows.",
                            f"{type(exc).__name__}: {exc}") from exc
