# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller: самостоятельный EXE «Мастер сети» (Windows 10/11 x64, onefile)."""

from pathlib import Path

ROOT = Path(SPECPATH)

datas = [
    (str(ROOT / "mastrnet" / "scripts"), "mastrnet/scripts"),
    (str(ROOT / "mastrnet" / "assets"), "mastrnet/assets"),
    (str(ROOT / "mastrnet" / "config" / "app.schema.json"), "mastrnet/config"),
]

# Папка .deps используется только при локальной сборке там, где psutil не
# установлен в системный Python. В обычном окружении она просто отсутствует.
pathex = [str(ROOT)]
if (ROOT / ".deps").is_dir():
    pathex.append(str(ROOT / ".deps"))

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=pathex,
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "_pytest"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MastrNet",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # Относительный путь разрешается относительно текущего каталога (при
    # двойном щелчке в Проводнике это папка с EXE). Так распаковка не зависит
    # от прав на общий %TEMP%; при необходимости TEMP переопределяет
    # run_mastrnet.bat, который явно задаёт рабочий каталог.
    runtime_tmpdir="mastrnet-runtime",
    icon=str(ROOT / "mastrnet" / "assets" / "mastrnet.ico"),
    version=str(ROOT / "tools" / "version_info.txt"),
)
