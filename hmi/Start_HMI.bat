@echo off
rem PACPS operator HMI launcher: starts the HMI server (if not already running) and opens it in the browser.
rem Do NOT open index.html directly - the page must be served by pacps_hmi.py to reach the PLC.
cd /d "%~dp0"
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8080/api/status -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if errorlevel 1 (
    start "PACPS HMI server" python "%~dp0pacps_hmi.py"
    timeout /t 2 /nobreak >nul
)
start "" http://127.0.0.1:8080
