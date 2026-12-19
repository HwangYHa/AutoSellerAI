# Non-destructive verification for local MercantOS running Docker Desktop.
# Run at repository root in PowerShell; produces only aggregate counts, no PII.
[CmdletBinding()]
param([switch]$SkipNpm)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
if (-not (Test-Path ".git")) { throw "Run at MercantOS repository root." }
Write-Host "[1/5] Python matching tests" -ForegroundColor Cyan
& python -m pytest tests/test_supplier_match_policy.py tests/test_supplier_auto_match.py -v
if ($LASTEXITCODE -ne 0) { throw "Supplier policy tests failed" }
Write-Host "[2/5] TypeScript / Next.js build" -ForegroundColor Cyan
if (-not $SkipNpm) {
  Push-Location web
  try {
    if (-not (Test-Path "node_modules/.bin/next")) {
      & npm install --no-audit --no-fund
      if ($LASTEXITCODE -ne 0) { throw "npm install failed" }
    }
    & npm run typecheck
    if ($LASTEXITCODE -ne 0) { throw "TypeScript failed" }
    & npm run build
    if ($LASTEXITCODE -ne 0) { throw "Next.js failed" }
  } finally { Pop-Location }
}
Write-Host "[3/5] PostgreSQL and queue containers" -ForegroundColor Cyan
& docker compose ps postgres redis seller-api seller-worker web-console
if ($LASTEXITCODE -ne 0) { throw "Docker stack status failed" }
Write-Host "[4/5] Read-only aggregate database counts" -ForegroundColor Cyan
$queries = @(
 "SELECT 'products='||COUNT(*) FROM os_products",
 "SELECT 'listings='||COUNT(*) FROM os_listings",
 "SELECT 'orders='||COUNT(*) FROM os_sales_orders",
 "SELECT 'offers='||COUNT(*) FROM os_supplier_offers"
)
foreach ($query in $queries) {
  & docker compose exec -T postgres psql -U autoseller -d autoseller -tAc $query
  if ($LASTEXITCODE -ne 0) { throw "Database aggregate query failed" }
}
Write-Host "[5/5] Loopback health" -ForegroundColor Cyan
$api = Invoke-RestMethod -Uri "http://127.0.0.1:8001/health" -TimeoutSec 15
$web = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:3000" -TimeoutSec 15
Write-Host "API healthy: $($api.ok), web HTTP: $($web.StatusCode)"
Write-Host "Tests and read-only checks finished. Live supplier credentials and mobile tests require owner verification." -ForegroundColor Green
