<#
.SYNOPSIS
    One-step restart of NexusOrchestrator on this server (run in an ADMINISTRATOR PowerShell).
.DESCRIPTION
    1. Stops the "NexusOrchestrator" scheduled task
    2. Stops ONLY the Python processes that belong to this install folder (other Python programs are left alone)
    3. Starts the task again
    4. Waits until the web site answers, and reports success or what to look at.

    Optional:  -InstallRequirements   also runs  pip install -r requirements.txt  with this install's .venv first.
    Run:       powershell -ExecutionPolicy Bypass -File .\restart_nexus.ps1
#>
param(
    [string]$TaskName = "NexusOrchestrator",
    [string]$Url = "",
    [int]$WaitSeconds = 90,
    [switch]$InstallRequirements
)

$ErrorActionPreference = "Stop"
$ProjectDir = $PSScriptRoot

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "Please run this from an Administrator PowerShell (right-click PowerShell, Run as administrator)." }

if (-not (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue)) {
    throw "Scheduled task '$TaskName' not found. Check the name with Get-ScheduledTask, or pass -TaskName."
}

if (-not $Url) {
    $port = 8080
    $envFile = Join-Path $ProjectDir ".env"
    if (Test-Path $envFile) {
        $m = Select-String -Path $envFile -Pattern '^\s*(PORT)\s*=\s*(\d+)' | Select-Object -First 1
        if ($m) { $port = [int]$m.Matches[0].Groups[2].Value }
    }
    $scheme = if (Select-String -Path $envFile -Pattern '^\s*SSL_CERTFILE\s*=\s*\S' -Quiet -ErrorAction SilentlyContinue) { "https" } else { "http" }
    $Url = "${scheme}://localhost:$port/api/license"
}

if ($InstallRequirements) {
    $py = Join-Path $ProjectDir ".venv\Scripts\python.exe"
    Write-Host "Installing requirements..." -ForegroundColor Cyan
    & $py -m pip install -r (Join-Path $ProjectDir "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE). Not restarting." }
}

Write-Host "Stopping task '$TaskName'..." -ForegroundColor Cyan
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue

# Only processes whose executable lives inside this folder (the .venv) or whose command line runs this run.py
$mine = Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object {
    ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($ProjectDir, [StringComparison]::OrdinalIgnoreCase)) -or
    ($_.CommandLine -and $_.CommandLine -like "*$ProjectDir*run.py*")
}
foreach ($p in $mine) {
    Write-Host "  stopping python PID $($p.ProcessId)"
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 3

Write-Host "Starting task '$TaskName'..." -ForegroundColor Cyan
Start-ScheduledTask -TaskName $TaskName

# Accept the server's own (possibly self-signed / internal CA) certificate for this local health check only
try { [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true } } catch {}
$deadline = (Get-Date).AddSeconds($WaitSeconds)
$ok = $false
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 3
    try {
        $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
        if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) { $ok = $true; break }
    } catch {
        if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -lt 500) { $ok = $true; break }
    }
}

if ($ok) {
    Write-Host "NexusOrchestrator is back up ($Url answered)." -ForegroundColor Green
} else {
    Write-Host "The site did not answer within $WaitSeconds seconds ($Url)." -ForegroundColor Red
    Write-Host "Look at: $ProjectDir\logs\task_startup.log  and  $ProjectDir\logs\" -ForegroundColor Yellow
    exit 1
}
