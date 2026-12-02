param (
    [string]$ErrorReason = "Simulated task failure for testing error capture"
)

Write-Host "Starting diagnostic test job..."
Write-Warning "Simulating a critical processing failure: $ErrorReason"
[Console]::Error.WriteLine("CRITICAL ERROR: Failed to reach external endpoint or process batch file.")
exit 1
