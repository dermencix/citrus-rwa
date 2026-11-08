<#
.SYNOPSIS
  M6.3 closed-loop comparison: plays a scenario once per seed and harvest policy on a fresh local
  chain, then writes the paired differences with `citrus plan compare` (data/plan/compare.md).

.DESCRIPTION
  Each run is a full `dev-reset.ps1 -Scenario ... -Seed ... -Policy ...` (several minutes each), so
  3 seeds x 2 policies take a while. Runs share yields, grades and behaviour draws per seed, so the
  difference between the two runs of a seed comes from the policy (ADR-0006). A stopped API or
  indexer is not needed; stop a running `citrus api` first (it holds citrus.exe).

.PARAMETER Scenario
  Scenario name in scenarios/ or a YAML path (default kumluca-100).

.PARAMETER Seeds
  Seeds to play (default 42, 7, 99).

.PARAMETER Policies
  Policies to play per seed (default naive, optimizer).
#>
param([string]$Scenario = "kumluca-100", [int[]]$Seeds = @(42, 7, 99), [string[]]$Policies = @("naive", "optimizer"))

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$reset = Join-Path $PSScriptRoot "dev-reset.ps1"

foreach ($seed in $Seeds) {
  foreach ($policy in $Policies) {
    Write-Host "==== $Scenario seed $seed, $policy ====" -ForegroundColor Yellow
    & $reset -Scenario $Scenario -Seed $seed -Policy $policy
  }
}

Push-Location (Join-Path $root "backend")
try {
  uv run citrus plan compare --scenario-name (Split-Path -LeafBase $Scenario)
  if ($LASTEXITCODE -ne 0) { throw "citrus plan compare failed (exit $LASTEXITCODE)" }
} finally { Pop-Location }
