@echo off
title Create an admin account
cd /d "%~dp0"
echo Create the first admin account for the dashboard.
echo The password you type is hidden and is not saved anywhere in plain text.
echo.
".venv\Scripts\python.exe" scripts\manage.py create-admin
echo.
pause
