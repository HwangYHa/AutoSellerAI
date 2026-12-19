# Requires Tailscale installed and the owner logged in on both PC and mobile.
# Run manually from an elevated PowerShell session. No router/DB ports exposed.
[CmdletBinding()]
param([switch]$Disable)
$ErrorActionPreference = "Stop"
$cli = "$env:ProgramFiles\Tailscale\tailscale.exe"
if (-not (Test-Path $cli)) { throw "Tailscale is not installed. Install from https://tailscale.com/download/windows" }
& $cli status
if ($LASTEXITCODE -ne 0) { throw "Tailscale sign-in required" }
if ($Disable) {
    & $cli serve --https=443 off
} else {
    $local = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:3000" -TimeoutSec 10
    if (-not $local.StatusCode) { throw "MercantOS web console is not available on localhost:3000" }
    # Private tailnet HTTPS only; NEVER use 'tailscale funnel'.
    & $cli serve --bg 3000
}
if ($LASTEXITCODE -ne 0) { throw "Tailscale Serve failed" }
& $cli serve status
