# Run Job Scheduler and open dashboard
$ProjectDir = "C:\neldevsrc\AntiGravity\JobScheduler"
Set-Location $ProjectDir

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " Starting Job Scheduler on Windows                        " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

$PythonExe = Join-Path $ProjectDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Error "Virtual environment not found at $PythonExe"
    exit 1
}

Start-Process "http://localhost:8080"
& $PythonExe run.py
