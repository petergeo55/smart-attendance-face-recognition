@echo off
title Stop Demo - Smart University Attendance
cd /d "%~dp0"
".venv\Scripts\python.exe" scripts\demo.py --stop
echo.
timeout /t 5
