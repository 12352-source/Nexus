<#
.SYNOPSIS
    Automated Windows Server Production Installer for NexusOrchestrator
.DESCRIPTION
    Verifies Python runtime, builds .venv, installs requirements, generates .env with a fresh
    256-bit Fernet ENCRYPTION_MASTER_KEY if missing, opens Windows Firewall port, and registers
    either an NSSM Windows Service (if nssm.exe is available) or a boot-time Scheduled Task.
#>
param(
    [int]$Port = 8080,
    [string]$DatabaseUrl = "",
    [switch]$SkipFirewall,
    [switch]$SkipServiceRegistration
)

$ErrorActionPreference = "Stop"
# Ensure TLS 1.2 is enabled on Windows Server 2016 PowerShell 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProjectDir = $PSScriptRoot
Set-Location $ProjectDir

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " NexusOrchestrator — Windows Server Production Installer" -ForegroundColor Cyan
Write-Host " Target Directory : $ProjectDir"
Write-Host "============================================================" -ForegroundColor Cyan

# 1. Verify Python 3.10+
$PyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PyCmd) {
    throw "Python 3.11+ was not found on PATH. Install 64-bit Python for All Users first."
}
Write-Host "[1/5] Found Python: $(python --version)" -ForegroundColor Green

# 2. Build Virtual Environment & Install Dependencies
if (-not (Test-Path "$ProjectDir\.venv\Scripts\python.exe")) {
    Write-Host "[2/5] Creating Python virtual environment (.venv)..." -ForegroundColor Cyan
    python -m venv "$ProjectDir\.venv"
}
Write-Host "[2/5] Installing Python dependencies from requirements.txt..." -ForegroundColor Cyan
& "$ProjectDir\.venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& "$ProjectDir\.venv\Scripts\pip.exe" install -r "$ProjectDir\requirements.txt" --quiet

# 3. Initialize Production .env & Encryption Key if not present
$EnvPath = "$ProjectDir\.env"
if (-not (Test-Path $EnvPath)) {
    Write-Host "[3/5] Generating .env with fresh 256-bit Vault Encryption Master Key..." -ForegroundColor Cyan
    Copy-Item "$ProjectDir\.env.example" $EnvPath
    $FernetKey = & "$ProjectDir\.venv\Scripts\python.exe" -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    $AuthSecret = & "$ProjectDir\.venv\Scripts\python.exe" -c "import secrets; print(secrets.token_urlsafe(48))"

    $EnvContent = Get-Content $EnvPath -Raw
    $EnvContent = $EnvContent -replace "# ENCRYPTION_MASTER_KEY=", "ENCRYPTION_MASTER_KEY=$FernetKey"
    $EnvContent = $EnvContent -replace "AUTH_SECRET_KEY=change-this-secret-signing-key-in-production", "AUTH_SECRET_KEY=$AuthSecret"
    $EnvContent = $EnvContent -replace "PORT=8080", "PORT=$Port"
    if ($DatabaseUrl) {
        $EnvContent = $EnvContent -replace "DATABASE_URL=sqlite:///scheduler.db", "DATABASE_URL=$DatabaseUrl"
    }
    Set-Content -Path $EnvPath -Value $EnvContent -Encoding UTF8
    Write-Host "      IMPORTANT: Back up ENCRYPTION_MASTER_KEY from $EnvPath in your password vault!" -ForegroundColor Yellow
} else {
    Write-Host "[3/5] Existing .env preserved at $EnvPath" -ForegroundColor Green
}

# Verify database schema initialization
& "$ProjectDir\.venv\Scripts\python.exe" -c "from app.database import init_db; init_db()"
Write-Host "      Database schema & seed defaults verified." -ForegroundColor Green

# 4. Configure Windows Defender Firewall Rule
if (-not $SkipFirewall) {
    $RuleName = "NexusOrchestrator Web & API (TCP $Port)"
    if (-not (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue)) {
        Write-Host "[4/5] Opening Windows Firewall inbound TCP port $Port..." -ForegroundColor Cyan
        New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Domain,Private | Out-Null
    } else {
        Write-Host "[4/5] Firewall rule '$RuleName' already exists." -ForegroundColor Green
    }
}

# 5. Register Persistent Windows Service (NSSM preferred, fallback to Boot Scheduled Task)
if (-not $SkipServiceRegistration) {
    $NssmCmd = Get-Command nssm -ErrorAction SilentlyContinue
    if ($NssmCmd) {
        Write-Host "[5/5] Registering native Windows Service 'NexusOrchestrator' via NSSM..." -ForegroundColor Cyan
        New-Item -ItemType Directory -Path "$ProjectDir\logs" -Force | Out-Null
        & nssm install NexusOrchestrator "$ProjectDir\.venv\Scripts\python.exe" "$ProjectDir\run.py"
        & nssm set NexusOrchestrator AppDirectory $ProjectDir
        & nssm set NexusOrchestrator DisplayName "NexusOrchestrator Automation Platform"
        & nssm set NexusOrchestrator Start SERVICE_AUTO_START
        & nssm set NexusOrchestrator AppStdout "$ProjectDir\logs\service-stdout.log"
        & nssm set NexusOrchestrator AppStderr "$ProjectDir\logs\service-stderr.log"
        Start-Service NexusOrchestrator
        Write-Host "      Windows Service 'NexusOrchestrator' is RUNNING!" -ForegroundColor Green
    } else {
        Write-Host "[5/5] NSSM not detected; registering Boot-Time Windows Scheduled Task..." -ForegroundColor Cyan
        & "$ProjectDir\setup_windows_startup.ps1" -InstallMode AtStartup
        Start-ScheduledTask -TaskName "NexusOrchestrator"
        Write-Host "      Scheduled Task 'NexusOrchestrator' started!" -ForegroundColor Green
    }
}

Write-Host "============================================================" -ForegroundColor Green
Write-Host " Installation Complete! Dashboard: http://localhost:$Port" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
