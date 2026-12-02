@echo off
title NexusOrchestrator
echo ==========================================================
echo Starting NexusOrchestrator on Windows...
echo Project Directory: %~dp0
echo ==========================================================

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Error: Virtual environment not found in .venv! Run install_windows_server.ps1 first.
    pause
    exit /b 1
)

echo Opening Web Dashboard: http://localhost:8080
start http://localhost:8080

.venv\Scripts\python.exe run.py
pause
