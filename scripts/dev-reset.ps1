<#
.SYNOPSIS
  Fresh local Citrus chain: (re)starts Anvil, deploys and seeds the contracts, migrates and seeds
  the database, and indexes once.

.DESCRIPTION
  Safe to run repeatedly. A running `citrus index --follow` notices the new chain (it looks like a
  reorg) and rebuilds its projections on its own. The spot exchange (M7.4) cannot: a running
  matching engine is stopped and its log, with the operator's tables, is emptied (exchange-reset);
  start the engine and `citrus settle --follow` again afterwards.

  Afterwards start, each in its own terminal:
    cd backend; uv run citrus index --follow
    cd backend; uv run citrus api
    cd engine;  cargo run --release        (spot exchange engine, M7.3)
    cd backend; uv run citrus settle --follow  (exchange bridge and settlement, M7.4)
    cd web;     npm run dev        -> http://localhost:5173

.PARAMETER Play
  Also play the M1 lifecycle (contracts/script/PlayLifecycle.s.sol) and a few spot fills
  (PlaySpotFill.s.sol) so every screen has data.

.PARAMETER Scenario
  Simulate a scenario v2 instead of the M1 single-tree setup: deploys an empty chain (SEED=false)
  and runs `citrus simulate`, e.g. -Scenario kumluca-100 (a name in scenarios/) or a YAML path.
  A scenario with an `exchange:` section (M7.6.4, e.g. kumluca-100-exchange) trades on the matching
  engine: the script builds it and starts it in the background before simulating (it keeps running).
  Scenarios with real data (M5: prices/weather mode replay or bootstrap) need the raw data first:
    cd backend; uv run citrus data fetch all     (hal.gov.tr history takes hours; runs once)
  The script ingests whatever is cached (idempotent) before simulating.

.PARAMETER Until
  With -Scenario: stop the simulation after this SimClock day, to continue in the web app.

.PARAMETER Seed
  With -Scenario: override the scenario seed.

.PARAMETER SaleOrder
  With -Scenario: order sellers reach the Hal each day, key | fifo | shuffled (citrus simulate --sale-order).

.PARAMETER Policy
  With -Scenario: override the harvest policy, naive or optimizer (M6.3). A finished run writes its
  outcome to data/plan/runs/ for `citrus plan compare`.

.PARAMETER Stop
  Only stop the background Anvil node and exit.
#>
param([switch]$Play, [string]$Scenario, [int]$Until = -1, [int]$Seed = -1, [string]$Policy, [string]$SaleOrder, [switch]$Stop)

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

if ($Stop) {
  Get-Process anvil -ErrorAction SilentlyContinue | Stop-Process -Force
  Get-Process citrus-engine -ErrorAction SilentlyContinue | Stop-Process -Force
  Write-Host "Anvil (and the matching engine) stopped."
  return
}

Invoke-Step "Postgres" { docker compose -f (Join-Path $root "docker-compose.yml") up -d --wait }

Invoke-Step "Matching engine (stop)" {
  # Its in-memory books belong to the old chain; it rebuilds from the (emptied) log on start.
  Get-Process citrus-engine -ErrorAction SilentlyContinue | Stop-Process -Force
}

Invoke-Step "Anvil (restart)" {
  Get-Process anvil -ErrorAction SilentlyContinue | Stop-Process -Force
  $anvil = (Get-Command anvil).Source
  # Created through WMI so Anvil is not tied to this terminal: a process started with Start-Process
  # stays in the caller's job object and dies when that terminal (or tool) closes.
  # 30 accounts: role accounts 0-6, the scenario investors 7-16, the price feeder 17, the exchange
  # operator 18 (SETTLER_ROLE, M7), the market maker 19 and the trader bots 20-29 (M7.6).
  $created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
    CommandLine = "`"$anvil`" --port 8545 --accounts 30 --silent"
  }
  if ($created.ReturnValue -ne 0) { throw "Could not start Anvil (WMI return value $($created.ReturnValue))" }
  Wait-Port 8545
  Write-Host "    Anvil runs in the background; stop it with .\scripts\dev-reset.ps1 -Stop"
}

if ($Scenario -and $Play) { throw "-Play and -Scenario are alternatives; pick one" }
$scenarioFile = $null
if ($Scenario) {
  $scenarioFile = if (Test-Path $Scenario) { (Resolve-Path $Scenario).Path } else { Join-Path $root "scenarios\$Scenario.yaml" }
  if (-not (Test-Path $scenarioFile)) { throw "Scenario not found: $Scenario" }
}

Push-Location (Join-Path $root "contracts")
try {
  # A scenario mints its own trees and SIM (ids 1..N), so its chain starts empty.
  $env:SEED = if ($scenarioFile) { "false" } else { "true" }
  try {
    Invoke-Step "Deploy contracts" { forge script script/DeployLocal.s.sol --rpc-url $rpc --broadcast --quiet }
  } finally { Remove-Item Env:SEED }
  if ($Play) {
    Invoke-Step "Play M1 lifecycle" { forge script script/PlayLifecycle.s.sol --rpc-url $rpc --broadcast --quiet }
    Invoke-Step "Play spot fills (M7.2)" { forge script script/PlaySpotFill.s.sol --rpc-url $rpc --broadcast --quiet }
  }
} finally { Pop-Location }

Push-Location (Join-Path $root "backend")
try {
  Invoke-Step "Database migrations" { uv run citrus db-upgrade }
  Invoke-Step "Exchange reset" { uv run citrus exchange-reset }
  if ($scenarioFile) {
    # Real data lives in the same database and survives resets; ingest picks up new raw files only.
    if (Test-Path (Join-Path $root "data\raw")) {
      Invoke-Step "Real data ingest" { uv run citrus data ingest }
      Invoke-Step "Real data check" { uv run citrus data check }
    }
    if (Select-String -Path $scenarioFile -Pattern '^exchange:' -Quiet) {
      # M7.6.4: the run trades on the engine, which must be up with an empty log (reset above).
      $cargo = Join-Path $HOME ".cargo\bin\cargo.exe"
      if (-not (Test-Path $cargo)) { $cargo = (Get-Command cargo).Source }
      $engineDir = Join-Path $root "engine"
      Invoke-Step "Matching engine (build)" { & $cargo build --release --quiet --manifest-path (Join-Path $engineDir "Cargo.toml") }
      Invoke-Step "Matching engine (start)" {
        $exe = Join-Path $engineDir "target\release\citrus-engine.exe"
        $created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
          CommandLine = "`"$exe`""; CurrentDirectory = $engineDir
        }
        if ($created.ReturnValue -ne 0) { throw "Could not start the engine (WMI return value $($created.ReturnValue))" }
        Wait-Port 8100
        Write-Host "    The engine runs in the background (127.0.0.1:8100); dev-reset stops it."
      }
    }
    $simArgs = @("run", "citrus", "simulate", "--scenario", $scenarioFile)
    if ($Until -ge 0) { $simArgs += @("--until", "$Until") }
    if ($Seed -ge 0) { $simArgs += @("--seed", "$Seed") }
    if ($Policy) { $simArgs += @("--policy", $Policy) }
    if ($SaleOrder) { $simArgs += @("--sale-order", $SaleOrder) }
    # simulate also indexes, verifies and checks the money/stock reports.
    Invoke-Step "Simulate $(Split-Path -Leaf $scenarioFile)" { & uv @simArgs }
  } else {
    Invoke-Step "Scenario seed" { uv run citrus seed }
    Invoke-Step "Index" { uv run citrus index }
    Invoke-Step "Verify" { uv run citrus verify }
  }
} finally { Pop-Location }

Write-Host ""
Write-Host "Local chain ready. Start the indexer, API and web app (see the header of this script)." -ForegroundColor Green
