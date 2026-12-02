<#
.SYNOPSIS
    External Automated Domain Account Password Rotation Script
.DESCRIPTION
    Allows external password management systems (Active Directory rotation scripts, CyberArk,
    BeyondTrust, AWS Secrets Manager) to automatically update an encrypted Domain Account password
    inside NexusOrchestrator without touching individual job configurations.
#>
param(
    [Parameter(Mandatory=$true)]
    [string]$CredentialName,

    [Parameter(Mandatory=$true)]
    [string]$NewPassword,

    [string]$SchedulerUrl = "http://localhost:8080",
    [string]$ApiKey = $env:NEXUS_ROTATOR_API_KEY,
    [string]$SourceSystem = "AD-Automated-Rotation"
)

$ErrorActionPreference = "Stop"
# Ensure TLS 1.2 is enabled for Windows Server 2016 PowerShell 5.1 compatibility
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Headers = @{
    "Content-Type" = "application/json"
}
if ($ApiKey) {
    $Headers["X-API-Key"] = $ApiKey
}

$Body = @{
    new_password      = $NewPassword
    rotated_by_system = $SourceSystem
} | ConvertTo-Json

$Endpoint = "$($SchedulerUrl.TrimEnd('/'))/api/credentials/by-name/$CredentialName/rotate-password"
$Response = Invoke-RestMethod -Uri $Endpoint -Method Put -Headers $Headers -Body $Body

Write-Host "Successfully rotated encrypted password for credential '$($Response.name)' ($($Response.domain)\$($Response.username)) at $($Response.password_updated_at)."
