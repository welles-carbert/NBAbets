@echo off
REM NBAbets launcher for Windows. Double-click to run.
cd /d "%~dp0"

if not exist .venv (
    echo [NBAbets] Creating virtual environment...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo [NBAbets] Python 3.11+ is required: https://www.python.org/downloads/
        pause
        exit /b 1
    )
)
call .venv\Scripts\activate.bat

echo [NBAbets] Installing/updating packages...
python -m pip install -q --disable-pip-version-check -r requirements.txt

if not exist .env copy .env.example .env >nul

echo [NBAbets] Starting at http://localhost:8000  (close this window to stop)
start "" cmd /c "timeout /t 3 >nul & start http://localhost:8000"
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
pause
