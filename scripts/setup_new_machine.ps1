# Set up the project on a new Windows machine after `git clone`.
# Run from the project folder in PowerShell:   powershell -ExecutionPolicy Bypass -File scripts\setup_new_machine.ps1
# Needs: Python 3.12 (py launcher) and PostgreSQL 17 installed (see README).
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path .venv)) { py -3.12 -m venv .venv }
& .venv\Scripts\python.exe -m pip install -q --upgrade pip
& .venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt -r ai_engine\requirements.txt
& .venv\Scripts\python.exe scripts\download_models.py

if (-not (Test-Path backend\.env)) {
  Copy-Item backend\.env.example backend\.env
  Write-Host "Created backend\.env from the example: set DATABASE_URL (or restore the private backup)."
}

Write-Host ""
Write-Host "Code and libraries are ready. Next:"
Write-Host " 1. Unzip the private backup (sua_private_*.zip) into this folder (students, photos, gallery, .env)."
Write-Host " 2. Create the database user/db (README) and restore: pg_restore -U attendance -h localhost -d attendance --clean database\attendance_*.dump"
Write-Host "    or start empty: cd backend; ..\.venv\Scripts\python.exe -m alembic upgrade head"
Write-Host " 3. Double-click 'Start Demo.bat'."
