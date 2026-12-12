@echo off
cd /d "%~dp0"

powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/api/status' -TimeoutSec 1; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
    start "" "http://127.0.0.1:8000"
    exit /b 0
)

start "" /B ".venv\Scripts\pythonw.exe" "server.py"
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8000"
