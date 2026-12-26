# Keep the Kairos API running: start uvicorn, and start it again if it ever exits.
# Registered as a Task Scheduler task that runs at boot (see register_api_task.ps1).
# Output goes to data/logs/api.log, rolled over to api.log.1 once it passes 10 MB.

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $ProjectRoot "data\logs"
$LogFile = Join-Path $LogDir "api.log"
$MaxLogBytes = 10MB
$RestartDelay = [TimeSpan]::FromSeconds(10)

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = Join-Path $env:USERPROFILE ".local\bin\uv.exe" }

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Set-Location -LiteralPath $ProjectRoot

while ($true) {
    if ((Test-Path -LiteralPath $LogFile) -and (Get-Item -LiteralPath $LogFile).Length -gt $MaxLogBytes) {
        Move-Item -LiteralPath $LogFile -Destination "$LogFile.1" -Force
    }

    Add-Content -LiteralPath $LogFile -Encoding utf8 -Value "`r`n[$(Get-Date -Format s)] Starting the API."

    # cmd does the redirect so stderr (where uvicorn logs) is appended as plain text.
    cmd.exe /c "`"$uv`" run uvicorn src.api.main:app --reload --reload-dir src --timeout-graceful-shutdown 5 --host 127.0.0.1 --port 8000 >> `"$LogFile`" 2>&1"

    Add-Content -LiteralPath $LogFile -Encoding utf8 -Value "[$(Get-Date -Format s)] The API exited with code $LASTEXITCODE; restarting in $($RestartDelay.TotalSeconds)s."
    Start-Sleep -Seconds $RestartDelay.TotalSeconds
}
