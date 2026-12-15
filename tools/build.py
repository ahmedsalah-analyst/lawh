"""Build Lawh.exe and the Windows installer.

Run from the project root with the clean build environment:
    .venv\\Scripts\\python tools\\build.py            # exe + installer
    .venv\\Scripts\\python tools\\build.py --no-installer

Steps: version file -> PyInstaller (onedir) -> licences + third-party notices ->
source.zip (GPL: the exact source of this build) -> self-test of the built exe ->
Inno Setup installer.
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
DIST = ROOT / "dist" / "Lawh"
WEBVIEW2 = BUILD / "cache" / "MicrosoftEdgeWebview2Setup.exe"
ISCC_CANDIDATES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
]
# runtime packages that end up inside Lawh.exe (build-only tools are not listed)
RUNTIME = ["PyMySQL", "cryptography", "cffi", "pycparser", "keyring", "jaraco.classes", "jaraco.context",
           "jaraco.functools", "more-itertools", "pywin32-ctypes", "openpyxl", "et_xmlfile", "pywebview",
           "pythonnet", "clr_loader", "bottle", "proxy_tools", "typing_extensions", "pyinstaller"]


def log(msg: str) -> None:
    print(f"[build] {msg}", flush=True)


def version() -> str:
    text = (ROOT / "lawh" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def numeric(v: str) -> tuple[int, int, int, int]:
    nums = [int(x) for x in re.findall(r"\d+", v.split(".dev")[0])][:4]
    return tuple(nums + [0] * (4 - len(nums)))  # type: ignore[return-value]


def write_version_file(v: str) -> None:
    n = numeric(v)
    BUILD.mkdir(exist_ok=True)
    (BUILD / "version_info.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={n}, prodvers={n}),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('ProductName', 'Lawh'),
    StringStruct('FileDescription', 'Lawh - MySQL manager'),
    StringStruct('FileVersion', '{v}'),
    StringStruct('ProductVersion', '{v}'),
    StringStruct('OriginalFilename', 'Lawh.exe'),
    StringStruct('LegalCopyright', 'GPL-3.0-or-later')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""", encoding="utf-8")


def pyinstaller() -> None:
    shutil.rmtree(DIST, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(ROOT / "dist"), "--workpath", str(BUILD / "pyinstaller"),
                    str(ROOT / "packaging" / "lawh.spec")], check=True, cwd=ROOT)


def licences() -> None:
    out = DIST / "licenses"
    out.mkdir(exist_ok=True)
    rows = []
    for name in RUNTIME:
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue
        meta = dist.metadata
        lic = meta.get("License-Expression") or meta.get("License") or ""
        if not lic or len(lic) > 60:
            lic = ", ".join(c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License"))
        target = out / meta["Name"]
        for f in dist.files or []:
            if re.search(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", f.name, re.I):
                target.mkdir(exist_ok=True)
                shutil.copyfile(f.locate(), target / f.name)
        rows.append(f"{meta['Name']} {dist.version} — {lic or 'see licenses folder'}")
    base_license = Path(sys.base_prefix) / "LICENSE.txt"
    if base_license.exists():
        (out / "Python").mkdir(exist_ok=True)
        shutil.copyfile(base_license, out / "Python" / "LICENSE.txt")
    rows.append(f"Python {sys.version.split()[0]} — PSF-2.0")
    rows.append("Tabulator 6.7.1 — MIT (lawh/ui/vendor/tabulator/LICENSE.txt)")
    rows.append("IBM Plex Sans Arabic 5.3.0 — SIL OFL 1.1 (lawh/ui/vendor/fonts/OFL.txt)")
    rows.append("Microsoft Edge WebView2 Runtime bootstrapper — Microsoft (installed only if missing)")
    (DIST / "THIRD_PARTY_NOTICES.txt").write_text(
        "Lawh includes the following third-party software:\n\n" + "\n".join(f"- {r}" for r in rows) + "\n",
        encoding="utf-8")
    shutil.copyfile(ROOT / "LICENSE", DIST / "LICENSE.txt")


def source_zip(v: str) -> None:
    """GPL: ship the exact source of this build (tracked + new files, minus ignored ones)."""
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT,
                           capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    with zipfile.ZipFile(DIST / "source.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in filter(None, files):
            p = ROOT / f
            if p.is_file():
                z.write(p, f"lawh-{v}/{f}")


def self_test() -> dict:
    out = Path(tempfile.mkdtemp()) / "selftest.json"
    r = subprocess.run([str(DIST / "Lawh.exe"), "--self-test", str(out)], timeout=120)
    report = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"ok": False}
    report["exit_code"] = r.returncode
    return report


def installer(v: str) -> Path:
    iscc = next((p for p in ISCC_CANDIDATES if p.exists()), None)
    if iscc is None:
        sys.exit("Inno Setup 6 not found (winget install JRSoftware.InnoSetup)")
    if not WEBVIEW2.exists():
        sys.exit(f"missing {WEBVIEW2}: download https://go.microsoft.com/fwlink/p/?LinkId=2124703")
    out = BUILD / "installer"
    subprocess.run([str(iscc), "/Q", f"/DAppVersion={v}", f"/DSourceDir={DIST}", f"/DWebView2Setup={WEBVIEW2}",
                    f"/DOutputDir={out}", str(ROOT / "packaging" / "lawh.iss")], check=True)
    return out / f"Lawh-Setup-{v}.exe"


def size_mb(path: Path) -> float:
    if path.is_file():
        return path.stat().st_size / 1e6
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) / 1e6


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-installer", action="store_true")
    args = ap.parse_args()
    if ".venv" not in sys.prefix:
        sys.exit("run with the clean build environment: .venv\\Scripts\\python tools\\build.py")
    v = version()
    log(f"version {v}")
    write_version_file(v)
    pyinstaller()
    licences()
    source_zip(v)
    log(f"dist/Lawh: {size_mb(DIST):.1f} MB")
    report = self_test()
    log("self-test: " + ("ok" if report.get("ok") else json.dumps(report, ensure_ascii=False)[:2000]))
    if not report.get("ok"):
        sys.exit(1)
    if not args.no_installer:
        exe = installer(v)
        log(f"installer: {exe} ({size_mb(exe):.1f} MB)")


if __name__ == "__main__":
    main()
