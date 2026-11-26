# Citrus — an agricultural digital twin with an on-chain commodity exchange

**Tarımsal dijital ikiz + blockchain + emtia piyasası simülatörü (eğitim projesi).**

Citrus models a citrus orchard in Kumluca, Antalya. It has 100 trees, six crops, real Hal (wholesale market) prices and real weather. The orchard's economy runs on a local Ethereum chain.

- Trees are NFTs. Investors who own a tree at the season snapshot have a right to its harvest.
- A producer reports the harvest, and an independent auditor approves the report.
- Each beneficiary claims an exact gram balance of a standard product lot. They can sell it to the Hal at a signed oracle price, or trade it with others.
- Trading happens on a spot exchange: a Rust matching engine with on-chain settlement, a trading terminal, and a fleet of market-maker and trader bots.

Price forecasts, a harvest-risk model and a harvest planner support each decision. Every number they show carries an honesty label.

![Citrus trading terminal](docs/img/terminal.png)

> **Scope.** Citrus is a learning project and a simulation. Tree NFTs grant no real ownership, income or delivery rights. All money (SIM) and all produce are simulated. It runs on a local Anvil chain (at most a testnet) and is never deployed to mainnet.

## What it does

| | |
|---|---|
| **Season lifecycle on chain.** A season moves through *open → snapshot → locked → harvest → reported → approved → finalized*. Beneficiaries choose harvest days. The producer reports, a separate auditor approves, and beneficiaries claim gram balances, with rounding rules that conserve every gram. Producer agreements can be harvest-share, fixed-fee or hybrid. | ![Tree detail](docs/img/tree.png) |
| **Spot exchange and terminal.** Orders are EIP-712 signatures matched by a Rust engine. An operator settles the fills on chain in batches. The terminal has candlesticks on the simulation calendar, indicators, an order book, a portfolio with average cost, and panels showing what the bots see. | ![Order book, order entry and trade tape](docs/img/exchange.png) |
| **Real data, honest models.** About 3,400 hal.gov.tr bulletins, hourly and daily weather, CPI, FX and USDA supply data feed the simulation. Forecasts are strictly as-of, with leakage tests. The harvest-risk rules are labelled *unvalidated*. Bot output is labelled *bot*, and nothing unvalidated is called "AI". | ![Analytics](docs/img/analytics.png) |

## Architecture

```
            ┌───────────────────────── local Anvil chain (31337) ─────────────────────────┐
            │ TreeNFT · SeasonManager · HarvestToken (ERC-1155 lots) · Marketplace         │
            │ HalBuyer · PriceFeed (EIP-712 oracle) · SpotSettlement · SimClock · SIM      │
            └──────▲──────────────────▲──────────────────────▲───────────────────▲─────────┘
     wallet txs    │       events     │      settle batches  │   signed prices   │  simulate
  ┌────────────────┴──┐   ┌───────────┴─────────┐   ┌────────┴────────┐   ┌──────┴──────────┐
  │ React + wagmi web │   │ indexer → Postgres  │   │ `citrus settle` │   │ `citrus feed`   │
  │ terminal, charts  │   │ projections, verify │   │ operator        │   │ `citrus simulate│
  └────────┬──────────┘   └───────────┬─────────┘   └────────▲────────┘   │  (bots, policy) │
           │ REST (+ engine WS)       │ read-only            │ fills      └─────────────────┘
           ▼                          ▼                      │
   ┌──────────────────────────────────────────┐   ┌──────────┴──────────┐
   │ FastAPI (read-only, no keys, SIWE)        │──►│ Rust matching engine │
   │ order checks against indexed state        │   │ deterministic, logged│
   └──────────────────────────────────────────┘   └─────────────────────┘
```

- **Contracts** (`contracts/`): Solidity 0.8.28, OpenZeppelin v5, Foundry. Amounts are integer grams and prices are SIM-wei per unit, with no decimals. Business rules use a simulated clock (`SimClock`), not `block.timestamp`.
- **Backend** (`backend/`): Python 3.14 with FastAPI, SQLAlchemy/Alembic and Postgres. The indexer projects chain events into tables. `citrus verify` compares every projection with the chain at the indexed block. The API never writes tables and never sends transactions.
- **Matching engine** (`engine/`): Rust. A pure state machine with no I/O, no wall clock and no randomness. Every applied command is logged before it is acknowledged, and the order book can be rebuilt from that log. Its acceptance rules mirror the settlement contract's.
- **Web** (`web/`): React 19, Vite, TypeScript (strict), Tailwind v4, wagmi + viem and TanStack Query. Charts use Lightweight Charts. Every write goes through one *simulate → sign → sent → confirmed → indexed* flow.
- **Simulation** (`citrus simulate`): replays real prices and weather over seven seasons, driving every actor through real transactions. The same seed always gives the same summary hash.

## Engineering

- **34 written contract invariants** (design doc §8.5), checked by invariant and fuzz tests. Every division has a rounding rule and a "total is conserved" test. Every privileged function has an "unauthorized caller reverts" test. Single and batch versions of the same action are tested for equivalence.
- **About 900 tests across four languages:** about 230 Foundry tests, about 570 pytest tests (unit, API and integration on a real Anvil chain), about 90 Rust tests including property tests, and TS unit tests. Playwright E2E runs the full stack (chain, database, API, engine, operator and a real market-maker bot) in isolation.
- **Shared test vectors** pin cross-language rules. The EIP-712 order hash, order commitment math, candle periods and indicators are each tested with the same vectors in Solidity, Python, TypeScript and Rust.
- **Determinism.** The engine is replayable from its log, the simulation is reproducible by seed, and an index rebuild from raw events gives identical projections.
- **13 ADRs** and a single design document (`docs/`, Turkish) record every decision, including the ones the project deliberately did not make.

## Status

| Milestone | Content | |
|---|---|---|
| M1–M3 | Contracts, indexer + API, web app | ✅ |
| M4 | 100-tree, 7-season simulation | ✅ |
| M5 | Real Hal prices and weather, signed price oracle | ✅ |
| M6 | Price forecasting, harvest risk, harvest planner, decision panel, tree valuation | ✅ |
| M7 | Spot exchange: settlement contract, Rust engine, operator, UI, market maker and trader bots, market-quality metrics, stress tests | ✅ |
| M8 | Trading terminal: market data, charts, indicators, portfolio, bot/forecast/risk panels | ✅ |
| M11 | Producer agreements: fixed-fee and hybrid contracts, compared across seeds | ✅ |
| M9–M10 | Forward contracts; then futures with margin, liquidation and a risk engine | planned |
| M12–M13 | Backtesting and autonomous agents; multi-farm ecosystem | planned |

## Running locally

Requirements: Docker (Postgres), [Foundry](https://getfoundry.sh), [uv](https://docs.astral.sh/uv/), Node 24 and Rust stable. The scripts are PowerShell.

```powershell
git clone --recurse-submodules https://github.com/dermencix/citrus-rwa
cd citrus-rwa
docker compose up -d
.\scripts\dev-reset.ps1 -Play        # fresh chain, deploy, migrations, seed, play the M1 flow, index, verify
```

Then, each in its own terminal:

```bash
cd backend && uv run citrus index --follow
cd backend && uv run citrus api                  # http://127.0.0.1:8000/docs
cd engine  && cargo run --release                # matching engine, 127.0.0.1:8100
cd backend && uv run citrus settle --follow      # exchange operator
cd web     && npm install && npm run dev         # http://localhost:5173
```

The full simulation needs the real data cache, which is not committed because the source licences are unclear. Download it once with `uv run citrus data fetch all`; this takes hours and resumes where it stopped. Then run `.\scripts\dev-reset.ps1 -Scenario kumluca-100-exchange`. [AGENTS.md](AGENTS.md) lists every command and the definition of done for each part.

## Repository

| Folder | |
|---|---|
| `contracts/` | Foundry project: contracts, tests, gas snapshots, deploy and play scripts |
| `backend/` | `citrus` CLI and API: indexer, simulation, data pipeline, ML, risk, planning, exchange operator, bots |
| `engine/` | Rust matching engine |
| `web/` | React app and Playwright E2E |
| `scenarios/` | Scenario YAMLs and bot fleet configs |
| `docs/` | Design document, ADRs, research notes (Turkish) |

## How it was built

Citrus was developed with AI coding agents (Claude Code), working from a written design document, ADRs and milestone plans. [AGENTS.md](AGENTS.md) holds the rules the agents follow and the definition of done for each part of the repository.

## License

[MIT](LICENSE). Real-world data (hal.gov.tr, Antalya wholesale market, Open-Meteo, TCMB, ECB, USDA PSD) is not included; check each source's own terms before downloading it.
