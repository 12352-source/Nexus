# Run NexusOrchestrator and open dashboard
$ProjectDir = $PSScriptRoot
Set-Location $ProjectDir

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " Starting NexusOrchestrator on Windows                    " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

$PythonExe = Join-Path $ProjectDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Error "Virtual environment not found at $PythonExe. Run .\install_windows_server.ps1 first."
    exit 1
}

Start-Process "http://localhost:8080"
& $PythonExe run.py
