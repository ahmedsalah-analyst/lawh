"""File logging for bug reports.

Policy: log operations, table names, counts and error codes. Never passwords,
never cell values, never LawhError.details (which can contain cell values).
The redaction filter is a safety net for passwords, not a licence to log data.
"""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .paths import logs_dir

_SECRET = re.compile(r"(?i)(\b(?:password|passwd|pwd|secret)\b['\"]?\s*[=:]\s*['\"]?)([^\s,'\"}]+)")


def redact(text: str) -> str:
    return _SECRET.sub(lambda m: f"{m.group(1)}***", text)


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        return True


def setup_logging(level: int = logging.INFO) -> Path:
    path = logs_dir() / "lawh.log"
    root = logging.getLogger("lawh")
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handler.addFilter(RedactFilter())
        root.addHandler(handler)
    root.setLevel(level)
    return path
