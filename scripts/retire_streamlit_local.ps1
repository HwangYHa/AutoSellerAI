# Retire local Streamlit :8501 references without printing credentials.
# Run from repository root with the MercantOS virtual environment activated.
[CmdletBinding()]
param([switch]$KeepInstalledPackage)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$envFile = Join-Path $root ".env"
if (Test-Path $envFile) {
    $original = [System.IO.File]::ReadAllText($envFile)
    $updated = $original
    # Change only old, named UI redirect fields; never rewrite unrelated secrets.
    $updated = [regex]::Replace($updated,
        '(?m)^SELLER_GUI_URL=\s*https?://(?:localhost|127\.0\.0\.1):8501[^\r\n]*$',
        'SELLER_GUI_URL=http://127.0.0.1:3000/threads')
    $updated = [regex]::Replace($updated,
        '(?m)^THREADS_OAUTH_SUCCESS_URL=\s*https?://(?:localhost|127\.0\.0\.1):8501[^\r\n]*$',
        'THREADS_OAUTH_SUCCESS_URL=http://127.0.0.1:3000/threads')
    if ($updated -ne $original) {
        $backupPath = "$envFile.bak.$(Get-Date -Format yyyyMMdd-HHmmss)"
        Copy-Item -LiteralPath $envFile -Destination $backupPath -ErrorAction Stop
        [System.IO.File]::WriteAllText($envFile, $updated, [System.Text.UTF8Encoding]::new($false))
        Write-Host "Old UI redirect settings updated; encrypted backup not changed." -ForegroundColor Green
        Write-Host "Backup: $backupPath" -ForegroundColor DarkGray
    } else {
        Write-Host "No :8501 UI redirects found." -ForegroundColor Green
    }
}
if (-not $KeepInstalledPackage) {
    $venvPython = Join-Path $root "venv\Scripts\python.exe"
    if (-not (Test-Path $venvPython)) { throw "MercantOS venv Python not found: $venvPython" }
    & $venvPython -m pip uninstall -y streamlit
    if ($LASTEXITCODE -ne 0) { throw "Streamlit uninstall failed" }
    & $venvPython -m pip check
    if ($LASTEXITCODE -ne 0) { Write-Warning "Remaining Python dependency conflicts need manual review." }
}
Write-Host "Port 8501 is not used by MercantOS Compose. Verify no other process is using that port." -ForegroundColor Cyan
