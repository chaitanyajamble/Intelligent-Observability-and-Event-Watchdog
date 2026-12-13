@echo off
cd /d "%~dp0"
if not exist "run.py" (
  echo run.py was not found. Extract the whole zip first, then double-click start.bat.
  pause
  exit /b 1
)
set "PY=py -3"
%PY% --version >nul 2>nul
if errorlevel 1 set "PY=python"
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.11 or newer from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during setup.
  pause
  exit /b 1
)
%PY% run.py
echo.
pause
