<#
.SYNOPSIS
  M11.5 producer agreement comparison: plays a scenario and its fixed-fee and hybrid variants once
  per seed on a fresh local chain, then writes the comparison with `citrus plan agreements`
  (data/plan/agreements.md).

.DESCRIPTION
  Each run is a full `dev-reset.ps1 -Scenario ... -Seed ...` (several minutes each): 3 seeds x 3
  agreements take about an hour. The three runs of a seed share yields, grades, prices and behaviour
  draws, so their differences come from the agreement (ADR-0013). The local dev chain is reset by
  every run; stop a running `citrus api` first (it holds citrus.exe).

.PARAMETER Scenario
  Base scenario name in scenarios/ (default kumluca-100); <name>-fixed and <name>-hybrid must exist.

.PARAMETER Seeds
  Seeds to play (default 42, 7, 99).
#>
param([string]$Scenario = "kumluca-100", [int[]]$Seeds = @(42, 7, 99))

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$reset = Join-Path $PSScriptRoot "dev-reset.ps1"

foreach ($seed in $Seeds) {
  foreach ($name in @($Scenario, "$Scenario-fixed", "$Scenario-hybrid")) {
    Write-Host "==== $name seed $seed ====" -ForegroundColor Yellow
    & $reset -Scenario $name -Seed $seed
    if ($LASTEXITCODE -ne 0) { throw "dev-reset $name seed $seed failed (exit $LASTEXITCODE)" }
  }
}

Push-Location (Join-Path $root "backend")
try {
  uv run citrus plan agreements --scenario-name $Scenario --seeds ($Seeds -join ",")
  if ($LASTEXITCODE -ne 0) { throw "citrus plan agreements failed (exit $LASTEXITCODE)" }
} finally { Pop-Location }
