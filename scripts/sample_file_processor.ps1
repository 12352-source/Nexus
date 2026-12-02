param (
    [string]$FilePath = $env:TRIGGER_FILE_PATH
)

Write-Host "=========================================="
Write-Host "   File Arrival Trigger Processed!        "
Write-Host "=========================================="
Write-Host "Triggered File : $FilePath"
Write-Host "Filename       : $env:TRIGGER_FILE_NAME"
Write-Host "Timestamp      : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Write-Host "------------------------------------------"

if (-not $FilePath -or -not (Test-Path $FilePath)) {
    Write-Warning "File not found or parameter not passed: $FilePath"
    exit 0
}

$fileInfo = Get-Item $FilePath
Write-Host "File Size      : $($fileInfo.Length) bytes"
Write-Host "Last Modified  : $($fileInfo.LastWriteTime)"

Write-Host "Previewing file contents:"
Get-Content -Path $FilePath -TotalCount 5

Write-Host "------------------------------------------"
Write-Host "File processing completed successfully!"
Write-Host "=========================================="
exit 0
