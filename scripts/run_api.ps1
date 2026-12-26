# Keep the Kairos API running: start uvicorn, and start it again if it ever exits.
# Registered as a Task Scheduler task that runs at boot (see register_api_task.ps1).
# Every start or restart writes a new log, data/logs/api-<date>_<time>.log. Old logs are kept.

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $ProjectRoot "data\logs"
$RestartDelay = [TimeSpan]::FromSeconds(10)

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = Join-Path $env:USERPROFILE ".local\bin\uv.exe" }

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Set-Location -LiteralPath $ProjectRoot

while ($true) {
    $LogFile = Join-Path $LogDir "api-$(Get-Date -Format 'yyyy-MM-dd_HHmmss').log"

    Add-Content -LiteralPath $LogFile -Encoding utf8 -Value "[$(Get-Date -Format s)] Starting the API."

    # cmd does the redirect so stderr (where uvicorn logs) is appended as plain text.
    cmd.exe /c "`"$uv`" run uvicorn src.api.main:app --reload --reload-dir src --timeout-graceful-shutdown 5 --host 127.0.0.1 --port 8000 >> `"$LogFile`" 2>&1"

    Add-Content -LiteralPath $LogFile -Encoding utf8 -Value "[$(Get-Date -Format s)] The API exited with code $LASTEXITCODE; restarting in $($RestartDelay.TotalSeconds)s."
    Start-Sleep -Seconds $RestartDelay.TotalSeconds
}
