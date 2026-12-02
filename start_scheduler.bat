@echo off
title Cloud Job Scheduler
echo ==========================================================
echo Starting Job Scheduler on Windows...
echo Project Directory: C:\neldevsrc\AntiGravity\JobScheduler
echo ==========================================================

cd /d "C:\neldevsrc\AntiGravity\JobScheduler"

if not exist ".venv\Scripts\python.exe" (
    echo Error: Virtual environment not found in .venv!
    pause
    exit /b 1
)

echo Opening Web Dashboard: http://localhost:8080
start http://localhost:8080

.venv\Scripts\python.exe run.py
pause
