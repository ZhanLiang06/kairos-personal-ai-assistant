# Register (or re-register) the Task Scheduler task that sends the finance report emails.
# It runs daily at 08:00. If the PC was off or asleep then, it runs as soon as it can,
# and the reports' own catch-up window and sent log decide what is still due.
# Runs as the current user whether or not anyone is signed in. Needs admin rights once:
#   powershell -ExecutionPolicy Bypass -File scripts/register_reports_task.ps1
# Run it now:   Start-ScheduledTask kairos-reports
# Remove it:    Unregister-ScheduledTask -TaskName kairos-reports -Confirm:$false

$ErrorActionPreference = "Stop"

$TaskName = "kairos-reports"
$Runner = Join-Path $PSScriptRoot "run_reports.ps1"

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Runner`""

$trigger = New-ScheduledTaskTrigger -Daily -At 8:00am

$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType S4U `
    -RunLevel Limited

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Description "Emails the Kairos weekly and monthly finance reports that are due." `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Force | Out-Null

Write-Output "Registered '$TaskName' (daily at 08:00). Run Start-ScheduledTask $TaskName to run it now."
