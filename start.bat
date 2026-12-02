@echo off
rem ---------------------------------------------------------------
rem  NIFTY Desk launcher: double-click to start the dashboard.
rem  - installs missing Python packages on first run
rem  - starts the server and opens http://127.0.0.1:8000
rem  - close this window (or press Ctrl+C) to stop the dashboard
rem ---------------------------------------------------------------
setlocal
cd /d "%~dp0"
title NIFTY Desk
set "URL=http://127.0.0.1:8000"

rem 1. Already running? Just open the page.
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing %URL%/api/markets -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }" >nul 2>&1
if %errorlevel%==0 (
    echo NIFTY Desk is already running. Opening it in your browser.
    if not defined NO_BROWSER start "" %URL%
    exit /b 0
)

rem 2. Find Python.
set "PY="
where python >nul 2>&1 && set "PY=python"
if not defined PY where py >nul 2>&1 && set "PY=py"
if not defined PY (
    echo.
    echo Python was not found. Install Python 3.10 or newer from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup, then run this file again.
    echo.
    pause
    exit /b 1
)

rem 3. Install packages if any are missing.
%PY% -c "import fastapi, uvicorn, pandas, numpy, sklearn, yfinance" >nul 2>&1
if errorlevel 1 (
    echo Installing required packages ^(first run only, takes a minute^)...
    %PY% -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo Package install failed. Check your internet connection and try again.
        pause
        exit /b 1
    )
)

rem 4. Open the browser once the server answers.
if not defined NO_BROWSER (
    start "" /min powershell -NoProfile -WindowStyle Hidden -Command "for ($i=0; $i -lt 90; $i++) { try { Invoke-WebRequest -UseBasicParsing %URL%/api/markets -TimeoutSec 2 | Out-Null; Start-Process '%URL%'; break } catch { Start-Sleep -Seconds 1 } }"
)

echo.
echo  NIFTY Desk is starting at %URL%
echo  Leave this window open. Close it or press Ctrl+C to stop.
echo.
%PY% server.py

echo.
echo The server stopped.
pause
