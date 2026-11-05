<#
.SYNOPSIS
  Fresh local Citrus chain: (re)starts Anvil, deploys and seeds the contracts, migrates and seeds
  the database, and indexes once.

.DESCRIPTION
  Safe to run repeatedly. A running `citrus index --follow` notices the new chain (it looks like a
  reorg) and rebuilds its projections on its own.

  Afterwards start, each in its own terminal:
    cd backend; uv run citrus index --follow
    cd backend; uv run citrus api
    cd web;     npm run dev        -> http://localhost:5173

.PARAMETER Play
  Also play the M1 lifecycle (contracts/script/PlayLifecycle.s.sol) so every screen has data.
#>
param([switch]$Play)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$rpc = "http://127.0.0.1:8545"

foreach ($dir in @((Join-Path $HOME ".foundry\bin"), (Join-Path $HOME ".local\bin"))) {
  if ((Test-Path $dir) -and -not ($env:PATH -split ";" -contains $dir)) { $env:PATH = "$dir;$env:PATH" }
}

function Wait-Port([int]$port, [int]$seconds = 20) {
  $deadline = (Get-Date).AddSeconds($seconds)
  while ((Get-Date) -lt $deadline) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect("127.0.0.1", $port); return } catch { Start-Sleep -Milliseconds 250 } finally { $client.Dispose() }
  }
  throw "Port $port did not open within $seconds s"
}

function Invoke-Step([string]$title, [scriptblock]$block) {
  Write-Host "==> $title" -ForegroundColor Cyan
  & $block
  if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "$title failed (exit $LASTEXITCODE)" }
}

Invoke-Step "Postgres" { docker compose -f (Join-Path $root "docker-compose.yml") up -d --wait }

Invoke-Step "Anvil (restart)" {
  Get-Process anvil -ErrorAction SilentlyContinue | Stop-Process -Force
  Start-Process -FilePath "anvil" -ArgumentList "--port", "8545", "--silent" -WindowStyle Minimized
  Wait-Port 8545
}

Push-Location (Join-Path $root "contracts")
try {
  Invoke-Step "Deploy + seed contracts" { forge script script/DeployLocal.s.sol --rpc-url $rpc --broadcast --quiet }
  if ($Play) {
    Invoke-Step "Play M1 lifecycle" { forge script script/PlayLifecycle.s.sol --rpc-url $rpc --broadcast --quiet }
  }
} finally { Pop-Location }

Push-Location (Join-Path $root "backend")
try {
  Invoke-Step "Database migrations" { uv run citrus db-upgrade }
  Invoke-Step "Scenario seed" { uv run citrus seed }
  Invoke-Step "Index" { uv run citrus index }
  Invoke-Step "Verify" { uv run citrus verify }
} finally { Pop-Location }

Write-Host ""
Write-Host "Local chain ready. Start the indexer, API and web app (see the header of this script)." -ForegroundColor Green
