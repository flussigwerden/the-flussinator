@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo THE FLUSSINATOR needs a virtual environment first.
  echo.
  echo   python -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)

echo Starting THE FLUSSINATOR...
echo.
".venv\Scripts\python.exe" run.py %*
if errorlevel 1 pause
