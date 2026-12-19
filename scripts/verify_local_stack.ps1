# Non-destructive verification for local MercantOS running Docker Desktop.
# Run at repository root in PowerShell; produces only aggregate counts, no PII.
[CmdletBinding()]
param(
    [switch]$SkipNpm,
    [ValidateSet("docker", "local")]
    [string]$PythonTestMode = "docker"
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
if (-not (Test-Path ".git")) { throw "Run at MercantOS repository root." }
Write-Host "[1/5] Python matching tests ($PythonTestMode)" -ForegroundColor Cyan
# Prefer the same Python and requirements installed in the production container.
# Both selected unit tests are read-only and contain no live supplier/API calls.
if ($PythonTestMode -eq "docker") {
    & docker compose ps --status running seller-api
    if ($LASTEXITCODE -ne 0) { throw "Seller API is not running. Deploy the stack first." }
    & docker compose exec -T seller-api python -m pytest tests/test_supplier_match_policy.py tests/test_supplier_auto_match.py -v
} else {
    & python -c "import filelock"
    if ($LASTEXITCODE -ne 0) {
        throw "Local Python environment is missing required packages. Run: python -m pip install -r requirements.txt"
    }
    & python -m pytest tests/test_supplier_match_policy.py tests/test_supplier_auto_match.py -v
}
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
Write-Host "API ok: $($api.ok), ready: $($api.ready), runtime: $($api.status), web HTTP: $($web.StatusCode)"
if ($api.status -eq "degraded" -and $null -ne $api.runtime) {
    foreach ($sectionName in @("database", "redis", "rq", "tasks", "configuration")) {
        $section = $api.runtime.$sectionName
        if ($null -ne $section -and $section.status -ne "ok") {
            $reason = [string]$section.reason
            if (-not $reason -and $section.missing_or_invalid) {
                $reason = "missing settings: " + ($section.missing_or_invalid -join ", ")
            }
            Write-Warning ("Runtime {0}: {1} {2}" -f $sectionName, $section.status, $reason)
            if ($sectionName -eq "rq" -and $section.queues) {
                foreach ($entry in $section.queues.PSObject.Properties) {
                    if ($entry.Value.status -ne "ok") {
                        Write-Warning ("RQ queue {0}: workers={1} waiting={2}; {3}" -f $entry.Name, $entry.Value.workers, $entry.Value.queued, $entry.Value.reason)
                    }
                }
            }
        }
    }
}
Write-Host "Tests and read-only checks finished. Live supplier credentials and mobile tests require owner verification." -ForegroundColor Green
