@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv || goto failed
)
rem Install again whenever requirements.txt has changed since the last successful install.
fc /b requirements.txt .venv\installed.txt >nul 2>&1
if errorlevel 1 (
  echo Installing libraries. The first time takes several minutes.
  .venv\Scripts\python -m pip install -r requirements.txt || goto failed
  copy /y requirements.txt .venv\installed.txt >nul
)
start "" /b cmd /c "timeout /t 8 >nul & start http://127.0.0.1:5000"
.venv\Scripts\python run.py
pause
exit /b
:failed
echo.
echo Setup failed. Check that Python 3.10 or newer is installed and that you are online.
pause
