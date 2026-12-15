"""Check the built dist/Lawh/Lawh.exe: self-test with a DB round trip, then open the real
window and save a screenshot. Uses a throwaway mysqld (temp datadir, free port).
Run:  python tools/check_dist.py
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

import pymysql
from PIL import ImageGrab

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "Lawh" / "Lawh.exe"
MYSQLD = os.environ.get("LAWH_MYSQLD", r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe")
user32 = ctypes.windll.user32


def start_mysqld(base: Path):
    subprocess.run([MYSQLD, "--no-defaults", "--initialize-insecure", f"--datadir={base / 'd'}"],
                   check=True, capture_output=True)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    proc = subprocess.Popen([MYSQLD, "--no-defaults", f"--datadir={base / 'd'}", f"--port={port}",
                             "--bind-address=127.0.0.1", "--mysqlx=OFF"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(180):
        try:
            return proc, port, pymysql.connect(host="127.0.0.1", port=port, user="root", autocommit=True)
        except pymysql.err.OperationalError:
            time.sleep(0.5)
    raise RuntimeError("mysqld did not start")


def find_window(pid: int) -> int | None:
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value == "لوح":
                found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def main() -> None:
    user32.SetProcessDPIAware()
    base = Path(tempfile.mkdtemp(prefix="lawh-dist-"))
    proc, port, root = start_mysqld(base)
    result = {}
    try:
        out = base / "selftest.json"
        env = {**os.environ, "LAWH_SELFTEST_PORT": str(port)}
        r = subprocess.run([str(EXE), "--self-test", str(out)], env=env, timeout=120)
        report = json.loads(out.read_text(encoding="utf-8"))
        result["self_test_ok"] = report["ok"] and r.returncode == 0
        result["db_round_trip"] = report["checks"].get("db_round_trip")
        result["keyring"] = report["checks"]["keyring"].get("value")

        env = {**os.environ, "LAWH_HOME": str(base / "home")}
        app = subprocess.Popen([str(EXE)], env=env)
        t0 = time.time()
        hwnd = None
        while time.time() - t0 < 30 and hwnd is None:
            time.sleep(0.5)
            hwnd = find_window(app.pid)
        result["window_seconds"] = round(time.time() - t0, 1)
        if hwnd:
            time.sleep(2.5)
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.5)
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            shot = base / "dist_window.png"
            ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom)).save(shot)
            result["screenshot"] = str(shot)
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        try:
            app.wait(timeout=20)
        except subprocess.TimeoutExpired:
            app.kill()
        result["app_exit_code"] = app.returncode
        log = base / "home" / "logs" / "lawh.log"
        result["log"] = log.read_text(encoding="utf-8").splitlines()[-3:] if log.exists() else None
    finally:
        try:
            root.cursor().execute("SHUTDOWN")
        except Exception:
            pass
        proc.wait(timeout=60)
        shutil.rmtree(base / "d", ignore_errors=True)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
