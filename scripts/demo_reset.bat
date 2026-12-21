@echo off
rem Wipe the DB and workspace, then rebuild "Demo Case 01" (10 synthetic files) and analyse it. Offline, CPU only.
cd /d "%~dp0\.."
if not exist ".venv\Scripts\python.exe" (
  echo .venv not found - see README "Windows setup".
  exit /b 1
)
.venv\Scripts\python.exe scripts\demo_setup.py --reset
if errorlevel 1 exit /b 1
echo.
echo Demo ready. Start the UI with:  .venv\Scripts\streamlit run app\Home.py
