"""Start Lawh: logging, the API bridge and the pywebview window."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
import time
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


_JOB_TEXT = {
    "backup": "يعمل البرنامج الآن على نسخة احتياطية. إذا أغلقته ستتوقف النسخة ولن يُحفظ ملفها.",
    "restore": "يعمل البرنامج الآن على استرجاع نسخة. إذا أغلقته سيتوقف الاسترجاع وتُحذف القاعدة الجديدة الناقصة.",
    "export": "يعمل البرنامج الآن على تصدير إلى Excel. إذا أغلقته سيتوقف التصدير ولن يُحفظ الملف.",
}


def _confirm_stop_job(kind: str) -> bool:
    flags = MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | MB_RIGHT | MB_RTLREADING | MB_TOPMOST
    text = _JOB_TEXT.get(kind, "توجد عملية جارية.") + "\n\nهل تريد الإغلاق رغم ذلك؟"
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

    close_asked = {"backup": False}

    def on_closing():
        if api._closing_ok:  # the close-time backup finished or was skipped
            return True
        if api._has_unsaved() and not _confirm_discard():
            return False
        job = api.job_running()
        if job:
            if not _confirm_stop_job(job):
                return False
            api.cancel_running_job()  # the job cleans up after itself (partial file / new database removed)
            for _ in range(100):
                if not api.job_running():
                    break
                time.sleep(0.1)
            if api.due_backups():
                api.skip_auto_backup()  # retried right after the next connect
            return True
        if not close_asked["backup"]:
            due = api.due_backups()
            if due:
                # keep the window open and let the page show «backing up before closing…»;
                # it calls finish_close() when done or skipped. (A second click on X closes at once.)
                close_asked["backup"] = True
                threading.Thread(target=api._emit, args=("close_backup", {"dbs": due}), daemon=True).start()
                return False
        elif api.due_backups():
            api.skip_auto_backup()
        return True

    window.events.closing += on_closing
    webview.start(debug=bool(os.environ.get("LAWH_DEBUG")), private_mode=True,
                  icon=str(UI_DIR / "assets" / "lawh.ico"))
    if api._session is not None:
        api._session.close()
    log.info("closed")


if __name__ == "__main__":
    main()
