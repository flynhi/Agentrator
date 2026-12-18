<#
.SYNOPSIS
  Start Agentrator on this Windows PC: NATS broker, hub + dashboard, and the
  connector (detects agent tools, bridges Herdr App).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\start.ps1
  Then open http://127.0.0.1:8787/ui/

  Connector only (hub runs on another machine):
  powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -ConnectorOnly -Nats nats://HUB_HOST:4222
#>
param(
  [switch]$ConnectorOnly,
  [string]$Nats = "nats://127.0.0.1:4222",
  [int]$Port = 8787,
  [string]$NatsVersion = "2.10.24",
  [switch]$Lan  # listen on all interfaces so other machines and phones can connect
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root ".tools"
$Logs = Join-Path $Root ".logs"
New-Item -ItemType Directory -Force -Path $Tools, $Logs | Out-Null

function Need($cmd, $hint) {
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { throw "$cmd not found. $hint" }
}
Need uv "Install it: powershell -c `"irm https://astral.sh/uv/install.ps1 | iex`""
$free = (Get-PSDrive (Split-Path -Qualifier $Root).TrimEnd(':')).Free
if ($free -lt 1GB) { throw ("Only {0:N0} MB free on this drive. Free some space first (Agentrator needs about 200 MB, plus room for logs)." -f ($free / 1MB)) }

Push-Location $Root
try {
  uv sync --quiet
  $hostAddr = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
  $secret = $null
  if ($Lan -and -not $ConnectorOnly) {
    # On the network, the broker and hub require a secret (made once, kept in .tools\).
    $secretFile = Join-Path $Tools "lan-token.txt"
    if (-not (Test-Path $secretFile)) {
      $bytes = New-Object byte[] 18
      [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
      [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_') | Set-Content -NoNewline $secretFile
    }
    $secret = (Get-Content -Raw $secretFile).Trim()
    if ($Nats -eq "nats://127.0.0.1:4222") { $Nats = "nats://$secret@127.0.0.1:4222" }
  }

  if (-not $ConnectorOnly) {
    # NATS broker: single binary, downloaded once into .tools\
    $natsExe = (Get-Command nats-server -ErrorAction SilentlyContinue).Source
    if (-not $natsExe) {
      $natsExe = Join-Path $Tools "nats-server.exe"
      if (-not (Test-Path $natsExe)) {
        $zip = Join-Path $Tools "nats.zip"
        $url = "https://github.com/nats-io/nats-server/releases/download/v$NatsVersion/nats-server-v$NatsVersion-windows-amd64.zip"
        Write-Host "Downloading nats-server $NatsVersion..."
        Invoke-WebRequest $url -OutFile $zip
        Expand-Archive $zip -DestinationPath $Tools -Force
        Copy-Item (Get-ChildItem $Tools -Recurse -Filter nats-server.exe | Select-Object -First 1).FullName $natsExe
        Remove-Item $zip
      }
    }
    if (-not (Get-NetTCPConnection -LocalPort 4222 -State Listen -ErrorAction SilentlyContinue)) {
      $natsArgs = @("-a", $hostAddr, "-p", "4222")
      if ($secret) { $natsArgs += @("--auth", $secret) }
      Start-Process $natsExe -ArgumentList $natsArgs -WindowStyle Hidden `
        -RedirectStandardError (Join-Path $Logs "nats.log") -RedirectStandardOutput (Join-Path $Logs "nats.out")
      Write-Host "NATS listening on ${hostAddr}:4222"
    } else { Write-Host "NATS already running on :4222" }

    # Dashboard build (needs Node.js; skipped if already built)
    # Rebuild when never built, or when the sources changed since (e.g. after git pull)
    $built = Join-Path $Root "web\dist\index.html"
    $stale = -not (Test-Path $built)
    if (-not $stale) {
      $newest = Get-ChildItem (Join-Path $Root "web\src"), (Join-Path $Root "web\index.html"), (Join-Path $Root "web\package.json") -Recurse -File |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
      $stale = $newest.LastWriteTime -gt (Get-Item $built).LastWriteTime
    }
    if ($stale) {
      if (Get-Command npm -ErrorAction SilentlyContinue) {
        Push-Location (Join-Path $Root "web")
        try {
          # --include=dev: the build tools are devDependencies, which npm skips when NODE_ENV=production
          npm ci --include=dev --no-audit --no-fund
          if ($LASTEXITCODE -ne 0) { throw "npm ci failed ($LASTEXITCODE)" }
          npm run build
          if ($LASTEXITCODE -ne 0) { throw "dashboard build failed ($LASTEXITCODE)" }
        } catch { Write-Warning "Dashboard not built: $_. The API still works." }
        finally { Pop-Location }
      } else { Write-Warning "Node.js not found: the API runs, but the dashboard isn't built." }
    }

    $env:AGENTRATOR_NATS_URL = $Nats
    $env:AGENTRATOR_DB = Join-Path $Root "agentrator.db"
    if ($secret) { $env:AGENTRATOR_API_TOKEN = $secret } else { Remove-Item Env:AGENTRATOR_API_TOKEN -ErrorAction SilentlyContinue }
    $hubArgs = "run", "agentrator-hub", "--host", $hostAddr, "--port", "$Port"
    Start-Process uv -ArgumentList $hubArgs -WindowStyle Hidden `
      -RedirectStandardError (Join-Path $Logs "hub.log") -RedirectStandardOutput (Join-Path $Logs "hub.out")
    Write-Host "Hub + dashboard: http://127.0.0.1:$Port/ui/"
    if ($secret) {
      $ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)' } | Select-Object -First 1).IPAddress
      Write-Host ""
      Write-Host "Phone (same Wi-Fi), open once: http://${ip}:$Port/ui/#token=$secret"
      Write-Host "This PC's browser, open once:  http://127.0.0.1:$Port/ui/#token=$secret"
      Write-Host "Other PCs: scripts\start.ps1 -ConnectorOnly -Nats nats://$secret@${ip}:4222"
      Write-Host "Keep these private: anyone with the secret can control your agents."
      Write-Host ""
    }
    Start-Sleep -Seconds 3
  }

  Write-Host "Connector running (Ctrl+C to stop). Logs: $Logs"
  uv run agentrator-connector --nats $Nats run
} finally {
  Pop-Location
}
