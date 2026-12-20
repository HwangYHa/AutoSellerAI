# Safe legacy Streamlit/8501 retirement. No DB, Docker volumes or source data touched.
[CmdletBinding()]
param([switch]$UninstallLocalStreamlit)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

if (-not (Test-Path "docker-compose.yml")) {
    throw "Run from MercantOS repository root."
}

Write-Host "[MercantOS] Checking legacy Streamlit 8501" -ForegroundColor Cyan
$published = (& docker compose config --format json | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0) { throw "Docker Compose configuration cannot be read." }
$exposed = @($published.services.PSObject.Properties | ForEach-Object {
    $_.Value.ports
} | Where-Object { $_ -and $_.published -eq "8501" })
if ($exposed.Count -gt 0) {
    throw "Port 8501 is still published in Docker Compose; remove this configuration before retiring Streamlit."
}
Write-Host "Docker Compose has no externally published 8501 port." -ForegroundColor Green

$py = Join-Path (Get-Location) "venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Warning "Local virtualenv Python was not found; no package changes made."
    exit 0
}
& $py -m pip show streamlit *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Streamlit is not installed in the local venv." -ForegroundColor Green
    exit 0
}
if (-not $UninstallLocalStreamlit) {
    Write-Host "Legacy Streamlit package remains in venv. Nothing was uninstalled." -ForegroundColor Yellow
    Write-Host "To explicitly uninstall it, rerun with -UninstallLocalStreamlit."
    exit 0
}
Write-Host "Explicit removal requested: local venv Streamlit only." -ForegroundColor Yellow
& $py -m pip uninstall -y streamlit
if ($LASTEXITCODE -ne 0) { throw "Could not remove Streamlit from the local venv." }
& $py -m pip check
if ($LASTEXITCODE -ne 0) {
    Write-Warning "Other Python dependency conflicts remain; inspect pip check output."
}
Write-Host "Legacy Streamlit removal finished. Docker/DB/services were not changed." -ForegroundColor Green
