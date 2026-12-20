# Safe legacy Streamlit/8501 retirement. No DB, Docker volumes or source data touched.
[CmdletBinding()]
param([switch]$UninstallLocalStreamlit)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

if (-not (Test-Path "docker-compose.yml")) {
    throw "Run from MercantOS repository root."
}

Write-Host "[MercantOS] Checking legacy Streamlit host port 8501 (secret-safe)" -ForegroundColor Cyan

$py = Join-Path (Get-Location) "venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Warning "Local virtualenv Python was not found; no package changes made."
    exit 0
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is required to validate published ports. Nothing was removed."
}
# Important: Compose's expanded config includes real API keys and passwords.
# Do not pipe the JSON via PowerShell 5.1: native pipeline encoding can corrupt
# JSON; do not print, log, deserialize or echo Compose environment content.
# Python captures Docker stdout in memory and prints only sanitized status.
& $py scripts/check_compose_legacy_ports.py --from-compose --port 8501
if ($LASTEXITCODE -ne 0) {
    throw "Port validation failed or 8501 is published. No package was removed."
}
Write-Host "Compose publishes no host port 8501." -ForegroundColor Green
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
