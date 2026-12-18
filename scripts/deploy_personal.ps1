param(
    [switch]$SkipGitSync,
    [switch]$SkipBackup,
    [switch]$SkipPiiMigration,
    [switch]$SkipLoadSmoke,
    [switch]$RunAuthenticatedE2E,
    [switch]$ValidateMarketplaceCredentials,
    [switch]$LegacyUI
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

function Invoke-Checked {
    param([string]$Label, [scriptblock]$Action)
    Write-Host ""
    Write-Host $Label -ForegroundColor Cyan
    & $Action
    if ($LASTEXITCODE -ne 0) { throw "$Label failed with exit code $LASTEXITCODE" }
}

function Get-DotEnvValue {
    param([string]$Name)
    if (-not (Test-Path ".env")) { return "" }
    $match = Get-Content ".env" | Where-Object { $_ -match ("^" + [regex]::Escape($Name) + "=") } | Select-Object -Last 1
    if (-not $match) { return "" }
    $value = $match.Substring($Name.Length + 1).Trim()
    if (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'"))) {
        $value = $value.Substring(1, $value.Length - 2)
    }
    return $value
}

Write-Host "=== AutoSellerAI Personal Production Deployment ===" -ForegroundColor Green
Write-Host "Mode: single-owner / loopback-only / PostgreSQL / encrypted PII"

if (-not (Test-Path ".git")) { throw "Run this script from the AutoSellerAI repository root." }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker CLI not found." }
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python not found." }

# Windows PowerShell 5.1 promotes native stderr to ErrorRecord. Docker Desktop can
# emit benign capability warnings (for example missing blkio throttle support)
# on stderr even when "docker info" succeeds. Run the probe through cmd.exe so
# readiness is decided only by Docker's process exit code, not warning text.
& cmd.exe /d /c "docker info 1>NUL 2>NUL"
$dockerInfoExitCode = $LASTEXITCODE
if ($dockerInfoExitCode -ne 0) { throw "Docker Desktop is not running." }

if ($SkipBackup -and -not $SkipPiiMigration) {
    throw "PII migration requires a verified backup. Use neither switch, or use both -SkipBackup -SkipPiiMigration."
}

if (-not $SkipGitSync) {
    Invoke-Checked "[1] Sync latest main" {
        & git switch main
        if ($LASTEXITCODE -ne 0) { throw "git switch main failed." }
        & git pull --ff-only origin main
        if ($LASTEXITCODE -ne 0) { throw "git pull --ff-only failed." }
    }
} else {
    Write-Host "[1] Git sync skipped" -ForegroundColor Yellow
}

Invoke-Checked "[2] Prepare personal production .env" {
    & python scripts\init_personal_env.py --apply
}

Invoke-Checked "[3] Validate Compose" {
    & docker compose config --quiet
}

Invoke-Checked "[4] Start PostgreSQL and Redis only" {
    & docker compose up -d postgres redis
}

$deadline = (Get-Date).AddMinutes(2)
$pgReady = $false
do {
    Start-Sleep -Seconds 2
    & docker compose exec -T postgres pg_isready -U autoseller -d autoseller *> $null
    $pgReady = ($LASTEXITCODE -eq 0)
} while (-not $pgReady -and (Get-Date) -lt $deadline)
if (-not $pgReady) { throw "PostgreSQL did not become ready." }

if (-not $SkipBackup) {
    Invoke-Checked "[5] Create and verify PostgreSQL backup" {
        & python scripts\postgres_backup.py backup-and-drill --output-dir backups
    }
} else {
    Write-Host "[5] Backup skipped by explicit request" -ForegroundColor Yellow
}

Invoke-Checked "[6] Rotate default PostgreSQL password if needed" {
    & python scripts\rotate_postgres_password.py --apply-if-default
}

Invoke-Checked "[7] Safely ensure PII encryption key" {
    & python scripts\ensure_data_key.py --apply
}

Invoke-Checked "[8] Gracefully stop application containers (volumes preserved)" {
    # Pause recurring scheduling before workers are stopped. The key expires on its
    # own so a failed deployment cannot leave automation permanently paused.
    & docker compose exec -T redis redis-cli SET seller-os:maintenance:reset deploy EX 600 *> $null
    if ($LASTEXITCODE -ne 0) { throw "Could not enable scheduler maintenance pause." }

    # Stop producers first, then give RQ workers time to finish their current job.
    & docker compose stop -t 60 seller-scheduler outbox-dispatcher
    if ($LASTEXITCODE -ne 0) { throw "Could not stop scheduler/dispatcher cleanly." }

    & docker compose stop -t 180 seller-worker image-worker seller-dangerous-worker threads-worker
    if ($LASTEXITCODE -ne 0) { throw "Could not stop RQ workers cleanly." }

    & docker compose down
}

Invoke-Checked "[9] Build current images" {
    & docker compose build --pull
}

Invoke-Checked "[10] Start personal production stack" {
    if ($LegacyUI) {
        & docker compose --profile legacy-ui up -d --force-recreate
    } else {
        & docker compose up -d --force-recreate
    }
    if ($LASTEXITCODE -ne 0) { throw "Could not start personal production stack." }

    & docker compose exec -T redis redis-cli DEL seller-os:maintenance:reset *> $null
    if ($LASTEXITCODE -ne 0) { throw "Could not resume scheduler after deployment." }
}

Write-Host ""
Write-Host "[11] Wait for service health" -ForegroundColor Cyan
$deadline = (Get-Date).AddMinutes(4)
$healthy = $false
do {
    Start-Sleep -Seconds 5
    try { $a = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:8001/health").StatusCode -eq 200 } catch { $a = $false }
    try { $w = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:3000/api/health").StatusCode -eq 200 } catch { $w = $false }
    if ($LegacyUI) {
        try { $s = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:8501/_stcore/health").StatusCode -eq 200 } catch { $s = $false }
    } else {
        $s = $true
    }
    try { $t = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:8000/health").StatusCode -eq 200 } catch { $t = $false }
    $healthy = $a -and $w -and $s -and $t
    Write-Host ("health api={0} web={1} legacy-ui={2} social={3}" -f $a,$w,($(if ($LegacyUI) { $s } else { "disabled" })),$t)
} while (-not $healthy -and (Get-Date) -lt $deadline)
if (-not $healthy) {
    & docker compose ps
    if ($LegacyUI) {
        & docker compose logs --tail=200 seller-api web-console autoseller social-api
    } else {
        & docker compose logs --tail=200 seller-api web-console social-api
    }
    throw "Personal production services failed health checks."
}

if (-not $SkipPiiMigration) {
    Invoke-Checked "[12] Encrypt existing canonical order PII" {
        & docker compose exec -T seller-api python scripts/encrypt_order_pii.py --dry-run
        if ($LASTEXITCODE -ne 0) { throw "PII dry-run failed." }
        & docker compose exec -T seller-api python scripts/encrypt_order_pii.py
        if ($LASTEXITCODE -ne 0) { throw "PII migration failed." }
        & docker compose exec -T seller-api python scripts/encrypt_order_pii.py --verify
        if ($LASTEXITCODE -ne 0) { throw "PII verification failed." }
    }
} else {
    Write-Host "[12] PII migration skipped by explicit request" -ForegroundColor Yellow
}

$sessionToken = ""
$sellerToken = Get-DotEnvValue "SELLER_API_TOKEN"
if ($RunAuthenticatedE2E) {
    Write-Host ""
    Write-Host "[13] Authenticated read-only E2E" -ForegroundColor Cyan
    $email = Read-Host "Owner email"
    $securePassword = Read-Host "Owner password" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
    try {
        $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        $headers = @{ Authorization = "Bearer $sellerToken" }
        $body = @{ tenant_slug = "default"; email = $email; password = $password } | ConvertTo-Json
        $login = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8001/api/v4/auth/login" -Headers $headers -ContentType "application/json" -Body $body
        $sessionToken = [string]$login.session_token
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        Remove-Variable password -ErrorAction SilentlyContinue
    }

    Invoke-Checked "Authenticated Commerce OS E2E" {
        & docker compose exec -T -e AUTOSELLER_SESSION_TOKEN=$sessionToken seller-api python scripts/e2e_readonly_smoke.py --base-url http://127.0.0.1:8001
    }

    if (-not $SkipLoadSmoke) {
        Invoke-Checked "Authenticated concurrent load smoke" {
            & docker compose exec -T -e AUTOSELLER_SESSION_TOKEN=$sessionToken seller-api python scripts/load_smoke.py --base-url http://127.0.0.1:8001 --requests 100 --concurrency 10 --p95-ms 5000 --max-error-rate 0
        }
    }

    try {
        $logoutHeaders = @{
            Authorization = "Bearer $sellerToken"
            "X-AutoSeller-Session" = $sessionToken
        }
        Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8001/api/v4/auth/logout" -Headers $logoutHeaders | Out-Null
    } catch {
        Write-Warning "Temporary E2E session could not be revoked automatically."
    }
} else {
    Write-Host "[13] Authenticated E2E skipped (use -RunAuthenticatedE2E when desired)" -ForegroundColor Yellow
}

if ($ValidateMarketplaceCredentials) {
    Invoke-Checked "[14] LIVE marketplace credential validation (read-only, zero mutations)" {
        & docker compose exec -T seller-api python scripts/marketplace_credential_readonly_e2e.py --platform all --confirm-live-readonly
    }
} else {
    Write-Host "[14] Live marketplace credential check skipped" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "[15] Strict personal production readiness" -ForegroundColor Cyan
& docker compose exec -T seller-api python scripts/production_readiness.py --strict
$readinessCode = $LASTEXITCODE

Write-Host ""
& docker compose ps
Write-Host ""
Write-Host "Personal production stack is running on loopback only:" -ForegroundColor Green
Write-Host "  Commerce OS: http://127.0.0.1:3000"
Write-Host "  Seller API:  http://127.0.0.1:8001/health"
if ($LegacyUI) {
    Write-Host "  Streamlit:    http://127.0.0.1:8501 (legacy compatibility)"
} else {
    Write-Host "  Streamlit:    disabled by default (use -LegacyUI to enable :8501)"
}
Write-Host "  Social API:   http://127.0.0.1:8000/health"
Write-Host ""
Write-Host "IMPORTANT: this script never uses docker compose down -v." -ForegroundColor Yellow

if ($readinessCode -ne 0) {
    Write-Warning "Stack is running, but Production Readiness still has blockers. Open http://127.0.0.1:3000/release for exact remediation."
    exit 2
}

Write-Host "Production Readiness: READY" -ForegroundColor Green
exit 0
