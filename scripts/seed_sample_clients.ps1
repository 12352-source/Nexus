<#
.SYNOPSIS
    Seeds (or cleans up) sample Client / Customer folders and sample jobs on a NexusOrchestrator instance
    so you can preview how the UI wraps and scales with 10+ clients.
.EXAMPLE
    # Seed 8 sample clients + sample jobs onto helmsdev02:
    .\scripts\seed_sample_clients.ps1 -BaseUrl "https://helmsdev02:8443"

    # Remove only the seeded sample clients & sample jobs when finished testing:
    .\scripts\seed_sample_clients.ps1 -BaseUrl "https://helmsdev02:8443" -Cleanup
#>
param(
    [string]$BaseUrl = "",
    [string]$Username = "admin",
    [string]$Password = $env:NEXUS_ADMIN_PASSWORD,
    [switch]$Cleanup
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# Allow corporate / self-signed certs in Windows PowerShell 5.1 if needed
if (-not ("TrustAllCertsPolicy" -as [type])) {
    Add-Type @"
    using System.Net;
    using System.Security.Cryptography.X509Certificates;
    public class TrustAllCertsPolicy : ICertificatePolicy {
        public bool CheckValidationResult(ServicePoint srvPoint, X509Certificate certificate, WebRequest request, int certificateProblem) {
            return true;
        }
    }
"@
}
[System.Net.ServicePointManager]::CertificatePolicy = New-Object TrustAllCertsPolicy

# Auto-detect live endpoint if -BaseUrl was not explicitly specified
if ([string]::IsNullOrWhiteSpace($BaseUrl)) {
    $Candidates = @(
        "https://helmsdev02:8443",
        "http://helmsdev02:8090",
        "https://helmsdev02:8090",
        "http://127.0.0.1:8090",
        "http://127.0.0.1:8080"
    )
    foreach ($Candidate in $Candidates) {
        try {
            $Health = Invoke-RestMethod -Uri "$Candidate/health" -Method Get -TimeoutSec 4 -ErrorAction Stop
            if ($Health.status -eq "ok" -or $Health.status -eq "healthy") {
                $BaseUrl = $Candidate
                Write-Host "Connected to NexusOrchestrator at $BaseUrl" -ForegroundColor Green
                break
            }
        } catch {}
    }
    if ([string]::IsNullOrWhiteSpace($BaseUrl)) {
        throw "Could not reach NexusOrchestrator automatically. Pass -BaseUrl explicitly, e.g. -BaseUrl 'https://helmsdev02:8443'"
    }
}

$Url = $BaseUrl.TrimEnd("/")

# Optional login token (works whether AUTH_REQUIRED is true or false)
$Headers = @{ "Content-Type" = "application/json" }
try {
    $LoginBody = @{ username = $Username; password = $Password } | ConvertTo-Json
    $AuthResp = Invoke-RestMethod -Uri "$Url/api/auth/login" -Method Post -Headers $Headers -Body $LoginBody -ErrorAction Stop
    if ($AuthResp.access_token) {
        $Headers["Authorization"] = "Bearer $($AuthResp.access_token)"
    }
} catch {
    Write-Host "Proceeding without Bearer token (unauthenticated dev mode or custom admin password)..." -ForegroundColor Yellow
}

$SampleClients = @(
    @{ name = "Acme Financial Services";   code = "SMP_ACME";    server = "batch-acme01.corp.local";    mode = "local" },
    @{ name = "Midwest State Education";   code = "SMP_MWEDU";   server = "batch-mwedu01.corp.local";   mode = "local" },
    @{ name = "NorthStar Banking Group";   code = "SMP_NSTAR";   server = "batch-nstar01.corp.local";   mode = "local" },
    @{ name = "Pacific Coast Healthcare";  code = "SMP_PACHEAL"; server = "batch-pacheal01.corp.local"; mode = "local" },
    @{ name = "Summit Student Servicing";  code = "SMP_SUMMIT";  server = "batch-summit01.corp.local";  mode = "local" },
    @{ name = "Great Lakes Credit Union";  code = "SMP_GLCU";    server = "batch-glcu01.corp.local";    mode = "local" },
    @{ name = "Metro University System";   code = "SMP_METROU";  server = "batch-metrou01.corp.local";  mode = "local" },
    @{ name = "Apex Municipal Partners";   code = "SMP_APEX";    server = "batch-apex01.corp.local";    mode = "local" }
)

if ($Cleanup) {
    Write-Host "Cleaning up sample jobs and sample client folders from $Url..." -ForegroundColor Cyan
    $Jobs = Invoke-RestMethod -Uri "$Url/api/jobs" -Method Get -Headers $Headers
    foreach ($j in $Jobs) {
        if ($j.name -like "sample-*") {
            Invoke-RestMethod -Uri "$Url/api/jobs/$($j.id)" -Method Delete -Headers $Headers | Out-Null
            Write-Host "  Removed sample job: $($j.name)" -ForegroundColor Gray
        }
    }
    $Customers = Invoke-RestMethod -Uri "$Url/api/customers" -Method Get -Headers $Headers
    foreach ($c in $Customers) {
        if ($c.code -like "SMP_*") {
            Invoke-RestMethod -Uri "$Url/api/customers/$($c.id)" -Method Delete -Headers $Headers | Out-Null
            Write-Host "  Removed sample client folder: $($c.name) ($($c.code))" -ForegroundColor Gray
        }
    }
    Write-Host "Cleanup complete!" -ForegroundColor Green
    exit 0
}

Write-Host "Seeding 8 sample Client Folders and sample jobs onto $Url..." -ForegroundColor Cyan
$ExistingCusts = Invoke-RestMethod -Uri "$Url/api/customers" -Method Get -Headers $Headers

foreach ($sc in $SampleClients) {
    $Match = $ExistingCusts | Where-Object { $_.code -eq $sc.code } | Select-Object -First 1
    if (-not $Match) {
        $Body = @{
            name                   = $sc.name
            code                   = $sc.code
            description            = "[Sample Client] Demo folder to preview multi-client UI layout & defaults"
            default_script_folder  = "scripts/customers/$($sc.code.ToLower())"
            default_target_server  = $sc.server
            default_execution_mode = $sc.mode
            default_variables      = @{ CLIENT_CODE = $sc.code; REGION = "US-Central" }
        } | ConvertTo-Json
        $Match = Invoke-RestMethod -Uri "$Url/api/customers" -Method Post -Headers $Headers -Body $Body
        Write-Host "  + Created Client Folder: $($Match.name) [$($Match.code)]" -ForegroundColor Green
    } else {
        Write-Host "  = Client Folder already exists: $($Match.name)" -ForegroundColor DarkGray
    }

    # Add 2 paused sample jobs per client so job counts populate without running unwanted tasks
    $JobSlug = $sc.code.ToLower().Replace("smp_", "")
    foreach ($jobDef in @(
        @{ name = "sample-$JobSlug-sftp-poll"; type = "interval"; val = "15m"; days = "mon,tue,wed,thu,fri"; desc = "Sample M-F 15m SFTP poll (Paused)" },
        @{ name = "sample-$JobSlug-nightly-extract"; type = "daily"; val = "21:30"; days = "mon,tue,wed,thu,fri"; desc = "Sample Nightly Extract (Paused)" }
    )) {
        try {
            $JobBody = @{
                name           = $jobDef.name
                description    = $jobDef.desc
                customer_id    = $Match.id
                script_type    = "powershell"
                script_content = "Write-Host 'Sample job for $($sc.name)'"
                schedule_type  = $jobDef.type
                schedule_value = $jobDef.val
                allowed_days   = $jobDef.days
                is_enabled     = $false
            } | ConvertTo-Json
            Invoke-RestMethod -Uri "$Url/api/jobs" -Method Post -Headers $Headers -Body $JobBody -ErrorAction Stop | Out-Null
            Write-Host "      -> Added paused sample job: $($jobDef.name)" -ForegroundColor Cyan
        } catch {}
    }
}

Write-Host "Done! Refresh your NexusOrchestrator browser tab to view all Client Folders." -ForegroundColor Green
