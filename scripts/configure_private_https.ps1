# Private tailnet HTTPS only. Never exposes Docker/DB/API ports.
# Tailscale Serve HTTPS requires HTTPS certificates and appropriate tailnet grants.
[CmdletBinding()]
param(
    [switch]$Disable,
    [switch]$CheckOnly
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0
if ($Disable -and $CheckOnly) { throw "Choose only one of -Disable and -CheckOnly." }

$cli = Join-Path $env:ProgramFiles "Tailscale\tailscale.exe"
if (-not (Test-Path $cli)) { throw "Tailscale is not installed. Visit https://tailscale.com/download/windows" }

& $cli status *> $null
if ($LASTEXITCODE -ne 0) { throw "Tailscale is offline or not authenticated. Sign in on both PC and phone." }
$status = & $cli status --json
if ($LASTEXITCODE -ne 0) { throw "Tailscale status check failed." }
$node = $status | ConvertFrom-Json
if (-not $node.Self -or -not $node.Self.DNSName) {
    throw "Tailscale MagicDNS hostname not available. Enable MagicDNS and HTTPS certificates."
}
$hostName = ([string]$node.Self.DNSName).TrimEnd('.')
if ($hostName -notmatch '^[a-zA-Z0-9-]+(\.[a-zA-Z0-9-]+)+$') {
    throw "Unexpected DNS hostname; refusing to configure HTTPS."
}
$url = "https://$hostName/"

if ($Disable) {
    & $cli serve --https=443 off
    if ($LASTEXITCODE -ne 0) { throw "Unable to disable Tailscale Serve." }
    Write-Host "MercantOS HTTPS Serve disabled. Docker ports remain loopback-only." -ForegroundColor Yellow
    exit 0
}

$local = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:3000/api/health" -TimeoutSec 15
if ($local.StatusCode -ne 200) { throw "MercantOS local web health is not 200." }

if (-not $CheckOnly) {
    # Do not use funnel: it exposes to the public internet.
    # --bg persists Serve configuration after the CLI terminates.
    & $cli serve --bg --https=443 "http://127.0.0.1:3000"
    if ($LASTEXITCODE -ne 0) { throw "Tailscale Serve configuration failed." }
}
Write-Host ""
Write-Host ("Private HTTPS URL: {0}" -f $url) -ForegroundColor Green
Write-Host "Accessible only to devices permitted by your tailnet grants." -ForegroundColor Cyan
Write-Host "Never use Tailscale Funnel or router port forwarding." -ForegroundColor Yellow
Write-Host "Check tailnet grants, HTTPS certs, and owner login before mobile use."
& $cli serve status
if ($LASTEXITCODE -ne 0) { throw "Could not retrieve Tailscale Serve status." }
if ($CheckOnly) {
    Write-Host "CheckOnly: configuration was not changed." -ForegroundColor Green
    exit 0
}

try {
    $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 20 -MaximumRedirection 3
    if ($response.StatusCode -ne 200) {
        Write-Warning "Remote HTTPS status was not 200; verify Tailscale Serve and login routing."
    }
} catch {
    # Serve may work on the phone when the host's tailnet DNS is not yet resolved.
    Write-Warning "Host could not complete the HTTPS self-check. Test from a phone on Tailscale."
}
