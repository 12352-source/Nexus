<#
.SYNOPSIS
    Brings an EXISTING NexusOrchestrator server up to the security-hardened release.
.DESCRIPTION
    Run this ON THE SERVER after copying the update over the install folder
    (create the package with prepare_server_copy.ps1 -> dist\NexusOrchestrator_Update).

    Steps: verify new code -> back up .env + SQLite DB -> stop the service/task -> run
    scripts\harden_existing_install.py (.env secrets, agent mode, default-password accounts) ->
    list jobs with invalid schedules -> restart -> health check.

    Re-runnable: nothing is changed when everything is already hardened.
.PARAMETER ProjectDir
    Install folder (default: the folder above this script).
.PARAMETER ServiceName
    NSSM service / Scheduled Task name (default NexusOrchestrator).
.PARAMETER DisableOperatorViewer
    Deactivate (instead of rotating) operator/viewer accounts that still use their default password.
.PARAMETER DryRun
    Report what would change; modify, stop and restart nothing.
.PARAMETER NoRestart
    Do not stop/start the server (stop it yourself first).
.PARAMETER PythonExe
    Interpreter to use (default: <ProjectDir>\.venv\Scripts\python.exe).
.EXAMPLE
    .\scripts\upgrade_server_security.ps1 -DryRun
    .\scripts\upgrade_server_security.ps1
    .\scripts\upgrade_server_security.ps1 -DisableOperatorViewer
#>
param(
    [string]$ProjectDir = (Split-Path -Parent $PSScriptRoot),
    [string]$ServiceName = "NexusOrchestrator",
    [switch]$DisableOperatorViewer,
    [switch]$DryRun,
    [switch]$NoRestart,
    [string]$PythonExe = ""
)

# Native tools (python) may write warnings to stderr; under Windows PowerShell 5.1 + Stop that becomes a
# terminating NativeCommandError. Use Continue and check $LASTEXITCODE explicitly instead.
$ErrorActionPreference = "Continue"
$ProjectDir = (Resolve-Path $ProjectDir).Path
if (-not $PythonExe) { $PythonExe = Join-Path $ProjectDir ".venv\Scripts\python.exe" }

function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }

Step "Checking install at $ProjectDir"
if (-not (Test-Path $PythonExe)) { Fail "Python not found at $PythonExe (use -PythonExe)." }
$SecurityPy = Join-Path $ProjectDir "app\security.py"
if (-not (Test-Path $SecurityPy)) { Fail "app\security.py not found: wrong -ProjectDir?" }
if (-not (Select-String -Path $SecurityPy -Pattern "LoginThrottle" -Quiet)) {
    Fail "The new security code is not in this folder yet. Copy dist\NexusOrchestrator_Update over it first."
}
$Helper = Join-Path $ProjectDir "scripts\harden_existing_install.py"
if (-not (Test-Path $Helper)) { Fail "scripts\harden_existing_install.py is missing from the update." }

# ---- Detect how the server runs
$Svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
$Task = Get-ScheduledTask -TaskName $ServiceName -ErrorAction SilentlyContinue
if ($Svc) { Write-Host "Server runs as Windows service '$ServiceName' ($($Svc.Status))." }
elseif ($Task) { Write-Host "Server runs as Scheduled Task '$ServiceName' ($($Task.State))." }
else { Write-Host "No service/task named '$ServiceName' found: restart steps will be skipped." -ForegroundColor Yellow; $NoRestart = $true }

function Stop-Server {
    if ($Svc -and $Svc.Status -eq "Running") { Stop-Service -Name $ServiceName -Force; Start-Sleep -Seconds 2 }
    elseif ($Task) { Stop-ScheduledTask -TaskName $ServiceName -ErrorAction SilentlyContinue; Start-Sleep -Seconds 2 }
}
function Start-Server {
    if ($Svc) { Start-Service -Name $ServiceName }
    elseif ($Task) { Start-ScheduledTask -TaskName $ServiceName }
}

# ---- Backup
if (-not $DryRun) {
    Step "Backing up .env and database"
    $Backup = Join-Path $ProjectDir ("backups\pre-hardening-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
    New-Item -ItemType Directory -Path $Backup -Force | Out-Null
    foreach ($f in @(".env", ".master.key", "scheduler.db", "scheduler.db-wal", "scheduler.db-shm")) {
        $p = Join-Path $ProjectDir $f
        if (Test-Path $p) { Copy-Item $p $Backup -Force; Write-Host "  saved $f" }
    }
    Write-Host "Backup folder: $Backup"
    Write-Host "(PostgreSQL deployments: take a database backup yourself before continuing.)" -ForegroundColor Yellow
}

# ---- Stop
if (-not $DryRun -and -not $NoRestart) {
    Step "Stopping server"
    Stop-Server
}

# ---- Harden
Step "Hardening .env and default accounts"
$HArgs = @($Helper, "--project-dir", $ProjectDir)
if ($DryRun) { $HArgs += "--dry-run" }
if ($DisableOperatorViewer) { $HArgs += "--disable-operator-viewer" }
& $PythonExe @HArgs
$HelperExit = $LASTEXITCODE
if ($HelperExit -ne 0) {
    Write-Host "Hardening helper failed (exit $HelperExit). Your backup is in $Backup." -ForegroundColor Red
    if (-not $DryRun -and -not $NoRestart) { Write-Host "Restarting the server on its previous configuration..."; Start-Server }
    exit 1
}

# ---- Schedules
Step "Checking job schedules (read-only)"
$DbFile = Join-Path $ProjectDir "scheduler.db"
if (Test-Path $DbFile) {
    & $PythonExe (Join-Path $ProjectDir "scripts\check_job_schedules.py") $DbFile
    if ($LASTEXITCODE -eq 1) { Write-Host "Fix or delete the jobs listed above in the dashboard (they never run)." -ForegroundColor Yellow }
} else {
    Write-Host "No local scheduler.db (PostgreSQL?): skipped. Re-create such jobs through the UI/API to validate them."
}

# ---- Restart + health check
if (-not $DryRun -and -not $NoRestart) {
    Step "Starting server"
    Start-Server
    $Port = 8080
    $EnvFile = Join-Path $ProjectDir ".env"
    if (Test-Path $EnvFile) {
        $m = Select-String -Path $EnvFile -Pattern '^\s*PORT\s*=\s*(\d+)' | Select-Object -First 1
        if ($m) { $Port = [int]$m.Matches[0].Groups[1].Value }
    }
    $ok = $false
    foreach ($i in 1..20) {
        Start-Sleep -Seconds 2
        try {
            $r = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 3 -ErrorAction Stop
            Write-Host "Health: $($r.status)  version $($r.version)" -ForegroundColor Green
            $ok = $true; break
        } catch { }
    }
    if (-not $ok) {
        Write-Host "No HTTP answer on port $Port (if you enabled HTTPS, check https://<server>:$Port/health in a browser). Log: $ProjectDir\logs\nexus_server.log" -ForegroundColor Yellow
    }
}

Step "Done"
if ($DryRun) { Write-Host "Dry run only: nothing was changed. Re-run without -DryRun to apply." -ForegroundColor Yellow }
else {
    Write-Host "Anything printed above under NEW PASSWORDS is shown once: store it, then delete .rotated_passwords.txt." -ForegroundColor Yellow
    Write-Host "If the report above says AUTH_SECRET_KEY was replaced, everyone must sign in again."
}
