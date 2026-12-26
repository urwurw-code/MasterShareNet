@echo off
setlocal
rem Portable launcher: switches to the EXE folder so that the relative
rem runtime_tmpdir (msn-runtime) is created next to the EXE. This also
rem works when the user's %%TEMP%% directory is restricted or unavailable.
cd /d "%~dp0"
set "BASE=%~dp0msn-temp"
if not exist "%BASE%" mkdir "%BASE%"
set "TEMP=%BASE%"
set "TMP=%BASE%"
start "" "%~dp0MSN.exe"
endlocal
