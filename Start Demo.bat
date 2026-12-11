@echo off
title Start Demo - Smart University Attendance
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The .venv folder is missing. See README for setup.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" scripts\demo.py %*
if errorlevel 1 (
  echo.
  echo Something needs fixing - read the PROBLEM line above.
  pause
) else (
  timeout /t 8
)
