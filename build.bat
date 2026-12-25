@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo  Windows Network Master - build of a standalone EXE
echo ============================================================

set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 (
    py -3.12 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY_CMD=py -3.12"
)
if not defined PY_CMD (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [ERROR] Python 3.12 or newer was not found.
    echo Install Python from https://www.python.org/downloads/windows/ and enable the py launcher.
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Creating a virtual environment in .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create the virtual environment.
        exit /b 1
    )
)
call ".venv\Scripts\activate.bat"

echo [2/5] Installing runtime, build and test dependencies ...
python -m pip install --disable-pip-version-check --upgrade pip
if errorlevel 1 exit /b 1
python -m pip install --disable-pip-version-check -r requirements-dev.txt
if errorlevel 1 exit /b 1

echo [3/5] Generating the application icon ...
python tools\make_icon.py
if errorlevel 1 exit /b 1

echo [4/5] Running the test suite ...
python -m pytest -q
if errorlevel 1 (
    echo [ERROR] Tests failed. The EXE was not built.
    exit /b 1
)

echo [5/5] Building dist\MastrNet.exe with PyInstaller ...
python -m PyInstaller --noconfirm --clean MastrNet.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller failed.
    exit /b 1
)

if not exist "dist\MastrNet.exe" (
    echo [ERROR] dist\MastrNet.exe was not found after the build.
    exit /b 1
)
copy /Y "tools\run_mastrnet.bat" "dist\run_mastrnet.bat" >nul

echo.
echo ============================================================
echo  Build completed: dist\MastrNet.exe
echo  Portable launcher: dist\run_mastrnet.bat
echo  Python is not required on target computers.
echo ============================================================
endlocal
exit /b 0
