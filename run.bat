@echo off
REM Launch syncpad (runs setup.bat first if needed).
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo Virtual environment not found - running setup first...
  call setup.bat
)
start "" .venv\Scripts\pythonw.exe launcher.py %*
