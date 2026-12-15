"""Start Lawh: logging, the API bridge and the pywebview window."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path

import webview

from .. import __version__
from ..logging_setup import setup_logging
from .api import Api

log = logging.getLogger("lawh")

UI_DIR = Path(__file__).resolve().parent.parent / "ui"

MB_YESNO, MB_ICONWARNING, MB_DEFBUTTON2 = 0x4, 0x30, 0x100
MB_RIGHT, MB_RTLREADING, MB_TOPMOST, IDYES = 0x80000, 0x100000, 0x40000, 6


def _confirm_discard() -> bool:
    flags = MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | MB_RIGHT | MB_RTLREADING | MB_TOPMOST
    text = "لديك تغييرات لم تُحفظ بعد. إذا أغلقت البرنامج الآن ستضيع.\n\nهل تريد الإغلاق دون حفظ؟"
    return ctypes.windll.user32.MessageBoxW(None, text, "لوح", flags) == IDYES


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--self-test":
        from .selftest import run
        sys.exit(run(sys.argv[2]))
    setup_logging()
    log.info("starting Lawh %s (python %s)", __version__, sys.version.split()[0])
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Lawh.App")  # own taskbar icon
    except Exception:
        pass
    api = Api()
    window = webview.create_window(
        "لوح", url=str(UI_DIR / "index.html"), js_api=api,
        width=1280, height=820, min_size=(960, 600), background_color="#F6F8F8", text_select=True,
    )
    api._attach(window)

    def on_closing():
        if api._has_unsaved() and not _confirm_discard():
            return False
        return True

    window.events.closing += on_closing
    webview.start(debug=bool(os.environ.get("LAWH_DEBUG")), private_mode=True,
                  icon=str(UI_DIR / "assets" / "lawh.ico"))
    if api._session is not None:
        api._session.close()
    log.info("closed")


if __name__ == "__main__":
    main()
