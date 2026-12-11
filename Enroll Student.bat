@echo off
title Enroll a student from the camera
cd /d "%~dp0"
".venv\Scripts\python.exe" -m ai_engine.capture_enroll %*
echo.
pause
