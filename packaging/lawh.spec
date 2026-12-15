# PyInstaller spec for Lawh (onedir, windowed). Built by tools/build.py from a clean .venv.
from pathlib import Path

ROOT = Path(SPECPATH).parent  # noqa: F821 (SPECPATH is provided by PyInstaller)

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "lawh" / "ui"), "lawh/ui")],
    hiddenimports=["keyring.backends.Windows"],
    excludes=["tkinter", "_tkinter", "test", "pytest", "_pytest", "setuptools", "pip", "PyInstaller", "pydoc_data"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Lawh",
    icon=str(ROOT / "lawh" / "ui" / "assets" / "lawh.ico"),
    version=str(ROOT / "build" / "version_info.txt"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Lawh", upx=False)  # noqa: F821
