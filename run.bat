@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title WiMon-CSUCC
rem   run.bat          -> http://127.0.0.1:5000   (this laptop only)
rem   run.bat lan      -> listen on 0.0.0.0 so the ESP32-C5 nodes can reach it
rem   run.bat nodemo   -> start with an empty database (no simulated demo data)
rem   run.bat 5001     -> use another port

rem ---- find Python (PATH, py launcher, or the default per-user install) ----
set "PY="
where python >nul 2>nul && python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py -3"
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY="%%D\python.exe""
if not defined PY (
  echo Python was not found. Install Python 3.12+ from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^)
  pause
  exit /b 1
)
echo Using Python: %PY%

if not exist ".venv\Scripts\python.exe" (
  if exist ".venv" rmdir /s /q ".venv"
  echo Creating virtual environment...
  %PY% -m venv .venv || (echo Failed to create .venv & pause & exit /b 1)
)
if not exist ".venv\.installed" (
  echo Installing requirements - first run only, needs internet...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || (echo Package install failed & pause & exit /b 1)
  echo ok> ".venv\.installed"
)

set "ARGS="
set "PORT=5000"
for %%A in (%*) do (
  if /I "%%A"=="lan" set "ARGS=!ARGS! --host 0.0.0.0"
  if /I "%%A"=="nodemo" set "ARGS=!ARGS! --no-demo"
  echo %%A| findstr /r "^[0-9][0-9]*$" >nul && set "PORT=%%A"
)
set "ARGS=%ARGS% --port %PORT%"

echo.
echo WiMon-CSUCC -^> http://127.0.0.1:%PORT%   ^(Ctrl+C to stop^)
echo First start generates simulated demo data and trains the models ^(about 30 seconds^).
echo.
start "" http://127.0.0.1:%PORT%
".venv\Scripts\python.exe" app.py %ARGS%
pause
