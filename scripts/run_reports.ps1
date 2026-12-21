# One run of the scheduled finance reports: send whatever weekly or monthly
# report is due for each user, then exit. Registered as the kairos-reports
# Task Scheduler task (see register_reports_task.ps1), which runs it daily.
# Output goes to data/logs/reports.log, rolled over to reports.log.1 past 5 MB.

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $ProjectRoot "data\logs"
$LogFile = Join-Path $LogDir "reports.log"
$MaxLogBytes = 5MB

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = Join-Path $env:USERPROFILE ".local\bin\uv.exe" }

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Set-Location -LiteralPath $ProjectRoot

if ((Test-Path -LiteralPath $LogFile) -and (Get-Item -LiteralPath $LogFile).Length -gt $MaxLogBytes) {
    Move-Item -LiteralPath $LogFile -Destination "$LogFile.1" -Force
}

# cmd does the redirect so stderr is appended as plain text, as run_api.ps1 does.
cmd.exe /c "`"$uv`" run python -m scripts.send_reports >> `"$LogFile`" 2>&1"
exit $LASTEXITCODE
