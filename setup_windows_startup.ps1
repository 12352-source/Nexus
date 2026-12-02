<#
.SYNOPSIS
    Registers the Job Scheduler in Windows Task Scheduler to run automatically in the background.
#>

$ProjectDir = "C:\neldevsrc\AntiGravity\JobScheduler"
$PythonExe = Join-Path $ProjectDir ".venv\Scripts\python.exe"
$TaskName = "LocalJobScheduler"

Write-Host "Registering Windows Scheduled Task: $TaskName..." -ForegroundColor Cyan

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "run.py" `
    -WorkingDirectory $ProjectDir

$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Principal $Principal `
    -Force

Write-Host "Task registered successfully! It will automatically start whenever you log into Windows." -ForegroundColor Green
Write-Host "To start it immediately, run: Start-ScheduledTask -TaskName '$TaskName'" -ForegroundColor Yellow
