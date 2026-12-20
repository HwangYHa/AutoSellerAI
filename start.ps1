$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
& docker compose up -d --build --remove-orphans
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Start-Process "http://127.0.0.1:3000"
