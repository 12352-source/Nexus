param (
    [string]$TaskName = "DefaultTask",
    [string]$Environment = "Production",
    [int]$SimulateWorkSeconds = 2
)

Write-Host "=========================================="
Write-Host "   PowerShell Job Execution Started       "
Write-Host "=========================================="
Write-Host "Timestamp   : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Write-Host "Task Name   : $TaskName"
Write-Host "Environment : $Environment"
Write-Host "PS Version  : $($PSVersionTable.PSVersion)"
Write-Host "Host OS     : $([System.Environment]::OSVersion.VersionString)"
Write-Host "Current Dir : $(Get-Location)"
Write-Host "------------------------------------------"

Write-Host "Simulating processing work ($SimulateWorkSeconds seconds)..."
Start-Sleep -Seconds $SimulateWorkSeconds

Write-Host "Job processing completed successfully."
Write-Host "=========================================="
exit 0
