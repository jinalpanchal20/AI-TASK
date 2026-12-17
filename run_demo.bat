@echo off
setlocal
title Maharshi Automation
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto install
echo [1/3] Creating the Python environment...
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "PY=python"
if not defined PY (
    echo Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ and tick "Add to PATH".
    goto failed
)
%PY% -m venv .venv || goto failed

:install
fc /b requirements.txt .venv\installed.txt >nul 2>nul && goto start
echo [2/3] Installing packages. The first time takes a few minutes...
.venv\Scripts\python -m pip install --disable-pip-version-check -q -r requirements.txt || goto failed
copy /y requirements.txt .venv\installed.txt >nul

:start
if not exist .env copy .env.example .env >nul
echo [3/3] Starting. Your browser opens by itself. Close this window to stop everything.
rem The API receives website form enquiries. It shares this window, so it stops together with the app.
start "" /b .venv\Scripts\python -m uvicorn api:app --port 8000 --log-level warning
.venv\Scripts\python -m streamlit run app.py
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo Something went wrong. Please read the message above.
pause
exit /b 1
