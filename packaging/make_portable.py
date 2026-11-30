"""Build a portable Windows folder/zip: official CPython (NuGet package) + pre-built
Windows wheels + this app + .bat launchers. Nothing is compiled; it runs on any
OS that has Python and pip (cross-downloads the win_amd64 wheels).

    python packaging/make_portable.py [--python 3.12.8] [--out dist]

The result, dist/DigatronAnalyzer-portable-win64.zip, is unzipped on the
Windows PC and started with "Digatron Analyzer.bat" - no install, no admin.
"""
from __future__ import annotations

import argparse
import glob
import io
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKGS = ["pandas>=2.0", "numpy>=1.24", "openpyxl>=3.1", "python-calamine>=0.2",
        "xlsxwriter>=3.1", "PySide6-Essentials>=6.5", "pyqtgraph>=0.13.3"]
# Qt parts the app never uses (it only needs QtCore/QtGui/QtWidgets)
PYSIDE_TRIM = ["qml", "translations", "*.exe", "opengl32sw.dll", "Qt6Quick*", "Qt6Qml*", "Qt6Designer*",
               "Qt6Pdf*", "QtQuick*.pyd", "QtQml.pyd", "QtDesigner.pyd", "QtPdf*.pyd", "include",
               "typesystems", "glue", "plugins/qmltooling", "plugins/designer", "plugins/qmllint", "plugins/qmlls"]

LAUNCHER = r"""@echo off
REM Portable launcher - no installation needed. Keep this file next to the "python" and "app" folders.
cd /d "%~dp0"
set "PYTHONPATH=%~dp0app"
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
start "" "%~dp0python\pythonw.exe" -m digatron_analyzer %*
"""
BATCH = r"""@echo off
REM Drag one or more Digatron export files onto this file to get an Excel report next to the first file.
cd /d "%~dp0"
set "PYTHONPATH=%~dp0app"
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
if "%~1"=="" (
  echo Drag and drop Digatron .xlsx/.csv file^(s^) of ONE test onto this .bat file.
  pause
  exit /b
)
"%~dp0python\python.exe" -m digatron_analyzer.cli %* -o "%~dpn1_report.xlsx"
echo.
pause
"""
README = """Digatron Analyzer - portable Windows version
============================================

No installation, no compiler, no admin rights, no internet needed.

1. Unzip this folder anywhere (Desktop, USB stick, network drive...).
2. Double-click  "Digatron Analyzer.bat"
3. Click "Open files..." (or drag & drop) and choose one or several
   Digatron .xlsx / .csv exports of the SAME test.

Batch mode: drag export file(s) onto
  "Analyze to Excel (drop files here).bat"
and a <file>_report.xlsx is written next to the first file.

Keep the "python" and "app" folders next to the .bat files.
To update the app later, replace only the "app" folder.
Requires 64-bit Windows 10 or 11.
"""


def _rm(path: str) -> None:
    for p in glob.glob(path):
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default="3.12.8", help="CPython version (NuGet 'python' package)")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    a = ap.parse_args()
    pyver = ".".join(a.python.split(".")[:2])
    target = os.path.join(a.out, "DigatronAnalyzer")
    shutil.rmtree(target, ignore_errors=True)
    os.makedirs(target)

    url = f"https://api.nuget.org/v3-flatcontainer/python/{a.python}/python.{a.python}.nupkg"
    print("Downloading", url)
    with urllib.request.urlopen(url) as r:
        z = zipfile.ZipFile(io.BytesIO(r.read()))
    pydir = os.path.join(target, "python")
    for name in z.namelist():
        if name.startswith("tools/") and not name.endswith("/"):
            dest = os.path.join(pydir, name[len("tools/"):])
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(name) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
    for d in ("include", "libs", "Lib/test", "Lib/idlelib", "Lib/ensurepip"):
        _rm(os.path.join(pydir, d))

    sp = os.path.join(pydir, "Lib", "site-packages")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "--platform", "win_amd64",
                           "--python-version", pyver, "--implementation", "cp", "--only-binary=:all:",
                           "--target", sp, *PKGS])
    for pat in PYSIDE_TRIM:
        _rm(os.path.join(sp, "PySide6", pat))
    for pat in ("bin", "pyqtgraph/examples"):
        _rm(os.path.join(sp, pat))

    shutil.copytree(os.path.join(ROOT, "digatron_analyzer"), os.path.join(target, "app", "digatron_analyzer"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(ROOT, "LICENSE"), os.path.join(target, "LICENSE.txt"))
    for name, text in (("Digatron Analyzer.bat", LAUNCHER), ("Analyze to Excel (drop files here).bat", BATCH),
                       ("README.txt", README)):
        with open(os.path.join(target, name), "w", newline="\r\n") as fh:
            fh.write(text)

    zpath = os.path.join(a.out, "DigatronAnalyzer-portable-win64.zip")
    _rm(zpath)
    shutil.make_archive(zpath[:-4], "zip", a.out, "DigatronAnalyzer")
    print("Built", zpath, f"({os.path.getsize(zpath) / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
