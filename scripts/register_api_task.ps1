# Register (or re-register) the Task Scheduler task that starts the Kairos API at boot.
# Runs as the current user whether or not anyone is signed in, with no time limit.
# A boot trigger needs admin rights: run this once from an elevated PowerShell.
#   powershell -ExecutionPolicy Bypass -File scripts/register_api_task.ps1
# Remove it again with:  Unregister-ScheduledTask -TaskName kairos-api -Confirm:$false

$ErrorActionPreference = "Stop"

$TaskName = "kairos-api"
$Runner = Join-Path $PSScriptRoot "run_api.ps1"

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Runner`""

$trigger = New-ScheduledTaskTrigger -AtStartup

$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType S4U `
    -RunLevel Limited

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Description "Starts the Kairos FastAPI server on 127.0.0.1:8000 at boot." `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Force | Out-Null

Write-Output "Registered '$TaskName'. It starts at the next boot; run Start-ScheduledTask $TaskName to start it now."
