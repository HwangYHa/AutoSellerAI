# Non-destructive owner-PC rollout with explicit opt-in for supplier refresh.
# Run from the MercantOS repository root, in Windows PowerShell.
[CmdletBinding()]
param(
    [switch]$SkipDeploy,
    [switch]$VerifyLiveSupplierApi,
    [switch]$EnableScheduledSupplierRefresh,
    [ValidateRange(30, 1440)][int]$SupplierRefreshMinutes = 360
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
if (-not (Test-Path ".git") -or -not (Test-Path "docker-compose.yml")) {
    throw "Run at G:\Dev\python-workspace\AutoSellerAI (MercantOS repo root)."
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker CLI required." }
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python required." }

function Invoke-Step([string]$Description, [scriptblock]$Body) {
    Write-Host "[MercantOS] $Description" -ForegroundColor Cyan
    # Avoid a previous native exit code leaking into PowerShell-only health steps.
    $global:LASTEXITCODE = 0
    & $Body
    if ($LASTEXITCODE -ne 0) { throw "$Description failed: exit code $LASTEXITCODE" }
}

# Do not read/write .env or Git untracked data/ directly here.
if (-not $SkipDeploy) {
    # deploy_personal makes a PostgreSQL backup AND performs a restore drill.
    Invoke-Step "Backup, restore drill, personal deployment" {
        & powershell -NoProfile -ExecutionPolicy Bypass -File scripts\deploy_personal.ps1 -SkipGitSync
    }
} else {
    # Operational verification always starts with a verifiable backup.
    Invoke-Step "Verified PostgreSQL backup before live checks" {
        & python scripts\postgres_backup.py backup-and-drill --output-dir backups
    }
}
Invoke-Step "Seller API + Commerce Web health" {
    # This is an in-process PowerShell call. Do NOT nest a -Command string:
    # Windows PowerShell may strip quotes around the ActionPreference enum.
    $api = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8001/health" -TimeoutSec 15
    $web = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:3000/api/health" -TimeoutSec 15
    if ($api.StatusCode -ne 200 -or $web.StatusCode -ne 200) {
        throw "Health probe failed: seller API=$($api.StatusCode), web=$($web.StatusCode)"
    }
}
Invoke-Step "Read-only persisted supplier mapping audit" {
    & docker compose exec -T seller-api python scripts/verify_supplier_live_data.py
}
if ($VerifyLiveSupplierApi -or $EnableScheduledSupplierRefresh) {
    Invoke-Step "Explicit provider read-only sample check" {
        & docker compose exec -T seller-api python scripts/activate_supplier_refresh.py --confirm-live-readonly
    }
}
if ($EnableScheduledSupplierRefresh) {
    # The gate calls the live providers again to prevent acting on stale output.
    # It only enables supplier_offer_sync, NEVER auto-purchase or marketplace mutation.
    Invoke-Step "Enable periodic supplier information refresh (guarded)" {
        & docker compose exec -T seller-api python scripts/activate_supplier_refresh.py --confirm-live-readonly --enable --interval-minutes $SupplierRefreshMinutes
    }
}
Invoke-Step "Live service status" { & docker compose ps }
Write-Host "Rollout verification finished. Actual completion requires observing results in /products/mapping#live-audit and /operations." -ForegroundColor Green
Write-Host "HTTPS mobile setup is a SEPARATE explicit action: scripts/configure_private_https.ps1."
