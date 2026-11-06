"""`citrus` command line: database, seed, indexer and API."""

from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import typer
from alembic import command
from alembic.config import Config

from citrus.config import BACKEND_ROOT, REPO_ROOT, get_settings

if TYPE_CHECKING:
    from citrus.data.datasets import CropSeries
    from citrus.simulation.scenario import ScenarioV2

app = typer.Typer(no_args_is_help=True, add_completion=False)


def alembic_upgrade(database_url: str) -> None:
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


@app.command("db-upgrade")
def db_upgrade() -> None:
    """Apply Alembic migrations."""
    alembic_upgrade(get_settings().database_url)


@app.command()
def seed(scenario: Path | None = None) -> None:
    """Load the scenario YAML into off-chain tables."""
    from citrus.db.session import session_scope
    from citrus.scenario.seed import load_scenario
    from citrus.scenario.seed import seed as seed_scenario

    spec = load_scenario(scenario or get_settings().scenario_file)
    with session_scope() as s:
        seed_scenario(s, spec)
    typer.echo(f"Seeded scenario {spec.name}: {len(spec.trees)} tree(s)")


@app.command()
def index(follow: bool = typer.Option(False, help="Keep polling for new blocks.")) -> None:
    """Ingest new chain events and update projections."""
    from citrus.db.session import get_engine
    from citrus.indexer.service import follow as follow_chain
    from citrus.indexer.service import index_once, make_registry

    settings = get_settings()
    registry = make_registry(settings)
    if follow:
        import logging

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
        follow_chain(get_engine(), registry, settings)
        return
    run = index_once(get_engine(), registry, settings)
    r = run.ingest
    if r.reorged:
        typer.echo(f"Reorg detected: rolled back to block {r.reorg_ancestor} and rebuilt projections")
    typer.echo(f"Blocks {r.from_block}..{r.to_block}: {r.inserted} new event(s), {run.projected} projected")


@app.command("index-rebuild")
def index_rebuild() -> None:
    """Wipe projections and replay every stored chain event."""
    from citrus.db.session import get_engine
    from citrus.indexer.service import make_registry, rebuild

    projected = rebuild(get_engine(), make_registry(get_settings()))
    typer.echo(f"Rebuilt projections from {projected} event(s)")


@app.command()
def verify() -> None:
    """Compare projections with live contract state; exit 1 on any difference."""
    from citrus.db.session import session_scope
    from citrus.indexer.service import make_registry
    from citrus.indexer.verify import verify as verify_db

    with session_scope() as s:
        diffs = verify_db(s, make_registry(get_settings()))
    for line in diffs:
        typer.echo(line)
    if diffs:
        typer.echo(f"{len(diffs)} difference(s)")
        raise typer.Exit(1)
    typer.echo("Projections match the chain")


@app.command()
def report(kind: str = typer.Argument("all", help="supply, stock or all")) -> None:
    """Money supply and stock reports; exit 1 if any consistency check fails."""
    from citrus.chain.registry import Deployment
    from citrus.db.session import session_scope
    from citrus.domain import reports
    from citrus.domain.units import format_kg, format_sim

    settings = get_settings()
    hal = Deployment.from_file(settings.deployments_file).addresses.get("HalBuyer", "").lower() or None
    checks: list[reports.Check] = []
    with session_scope() as s:
        if kind in ("supply", "all"):
            money = reports.money_supply(s, hal)
            typer.echo("SIM para arzı")
            for reason, amount in sorted(money.minted_by_reason.items()):
                typer.echo(f"  mint · {reason:<20} {format_sim(amount):>22}")
            for group, amount in sorted(money.held_by_group.items()):
                typer.echo(f"  elde · {group:<20} {format_sim(amount):>22}")
            checks += money.checks
        if kind in ("stock", "all"):
            stock = reports.stock(s)
            typer.echo("Ürün stoku")
            for name, grams in vars(stock.total).items():
                typer.echo(f"  {name:<12} {format_kg(grams):>18}")
            checks += stock.checks
    failed = [c for c in checks if not c.ok]
    for c in checks:
        typer.echo(f"{'✓' if c.ok else '✗'} {c.name}: {c.detail}")
    if failed:
        raise typer.Exit(1)


@app.command()
def simulate(
    scenario: Path = typer.Option(..., help="Scenario v2 YAML, e.g. ../scenarios/kumluca-100.yaml"),
    seed: int | None = typer.Option(None, help="Override the scenario seed."),
    until: int | None = typer.Option(None, help="Stop after this SimClock day (continue in the web app)."),
) -> None:
    """Play a scenario on the local chain (deploy with SEED=false first), then index and check reports."""
    from citrus.db.session import get_engine, session_scope
    from citrus.domain import reports
    from citrus.indexer.service import index_once, make_registry
    from citrus.indexer.verify import verify as verify_db
    from citrus.simulation.runner import Simulator
    from citrus.simulation.scenario import load_scenario_v2

    settings = get_settings()
    spec = load_scenario_v2(scenario)
    if seed is not None:
        spec = spec.model_copy(update={"seed": seed})
    registry = make_registry(settings)
    engine = get_engine()
    result = Simulator(registry, engine, spec, log=typer.echo).run(until=until)
    typer.echo(f"simülasyon #{result.run_id}: gün {result.final_day}, {result.transactions} işlem")
    typer.echo(f"özet hash: {result.summary_hash}")

    run = index_once(engine, registry, settings)
    typer.echo(f"index: {run.ingest.inserted} event, {run.projected} projekte edildi")
    hal = registry.deployment.addresses.get("HalBuyer", "").lower() or None
    with session_scope(engine) as s:
        diffs = verify_db(s, registry)
        checks = [*reports.money_supply(s, hal).checks, *reports.stock(s).checks]
    for line in diffs:
        typer.echo(f"verify: {line}")
    for c in checks:
        typer.echo(f"{'✓' if c.ok else '✗'} {c.name}: {c.detail}")
    if diffs or not all(c.ok for c in checks):
        raise typer.Exit(1)


@app.command("sync-abis")
def sync_abis() -> None:
    """Copy contract ABIs from contracts/out (run `forge build` first)."""
    from citrus.chain.registry import sync_abis as sync

    for path in sync(get_settings().contracts_out_dir):
        typer.echo(f"wrote {path.name}")


@app.command()
def openapi(out: Path | None = typer.Option(None, help="Write to this file instead of stdout.")) -> None:
    """Print the OpenAPI schema (input for the web app's typed API client)."""
    import json

    from citrus.api.app import create_app

    text = json.dumps(create_app().openapi(), indent=2, ensure_ascii=False) + "\n"
    if out is None:
        typer.echo(text, nl=False)
    else:
        out.write_text(text, encoding="utf-8")
        typer.echo(f"wrote {out}")


@app.command()
def api(host: str = "127.0.0.1", port: int = 8000, reload: bool = False) -> None:
    """Run the HTTP API."""
    import uvicorn

    uvicorn.run("citrus.api.app:app", host=host, port=port, reload=reload)


# ---------------------------------------------------------------------------- real data (M5)

data_app = typer.Typer(no_args_is_help=True, help="Real market and weather data (ADR-0003).")
app.add_typer(data_app, name="data")

DATA_SOURCES = ("halgov", "antalya", "weather", "cpi")


def _parse_day(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


@data_app.command("fetch")
def data_fetch(
    source: str = typer.Argument(..., help="halgov, antalya, weather, cpi or all"),
    start: str | None = typer.Option(None, "--from", help="First day (YYYY-MM-DD); default: source start"),
    end: str | None = typer.Option(None, "--to", help="Last day (YYYY-MM-DD); default: today"),
    location: list[str] = typer.Option(["kumluca", "finike"], help="Weather location(s)"),
) -> None:
    """Download raw files into data/raw/ (only what is not cached yet)."""
    from citrus.data import fetch
    from citrus.data.http import SourceError, make_client
    from citrus.data.sources import antalya, halgov, openmeteo
    from citrus.data.store import RawStore

    settings = get_settings()
    store = RawStore(settings.data_dir / "raw")
    client = make_client(settings)
    today = date.today()
    first, last = _parse_day(start), _parse_day(end) or today
    sources = DATA_SOURCES if source == "all" else (source,)
    if any(s not in DATA_SOURCES for s in sources):
        raise typer.BadParameter(f"unknown source {source!r}; choose from {', '.join(DATA_SOURCES)} or all")
    try:
        for name in sources:
            if name == "halgov":
                r = fetch.fetch_halgov(
                    store, client, first or halgov.FIRST_DAY, last, today=today, log=typer.echo
                )
            elif name == "antalya":
                r = fetch.fetch_antalya(
                    store, client, first or antalya.FIRST_DAY, last, today=today, log=typer.echo
                )
            elif name == "weather":
                for loc in location:
                    r = fetch.fetch_weather(store, client, loc, first or openmeteo.FIRST_DAY, today=today)
                    typer.echo(f"weather {loc}: {r.summary()}")
                continue
            else:
                r = fetch.fetch_cpi(store, client)
            typer.echo(f"{name}: {r.summary()}")
    except SourceError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc


@data_app.command("ingest")
def data_ingest(source: str = typer.Argument("all", help="halgov, antalya, weather, cpi or all")) -> None:
    """Parse cached raw files into Postgres (idempotent; unchanged files are skipped)."""
    from citrus.data.ingest import INGESTERS
    from citrus.data.store import RawStore
    from citrus.db.session import session_scope

    store = RawStore(get_settings().data_dir / "raw")
    keys = {"halgov": "halgov", "antalya": "antalya", "weather": "openmeteo", "cpi": "tcmb"}
    names = DATA_SOURCES if source == "all" else (source,)
    if any(n not in keys for n in names):
        raise typer.BadParameter(f"unknown source {source!r}")
    failed = False
    for name in names:
        with session_scope() as s:
            result = INGESTERS[keys[name]](s, store, typer.echo)
        typer.echo(f"{name}: {result.summary()}")
        failed = failed or bool(result.failed)
    if failed:
        raise typer.Exit(1)


@data_app.command("check")
def data_check() -> None:
    """Mark outliers and print coverage and data-quality issues. Exit 1 on critical problems."""
    from citrus.data.check import run_check
    from citrus.db.session import session_scope

    with session_scope() as s:
        report = run_check(s)
    for c in report.sources:
        span = f"{c.first_day}..{c.last_day}" if c.first_day else "no data"
        issues = ", ".join(f"{k} {v}" for k, v in sorted(c.issues.items())) or "none"
        typer.echo(
            f"{c.source:<20} {span:<24} {c.rows:>8} row(s), {c.days_with_data} day(s), "
            f"longest gap {c.longest_gap_days} d, files {c.files} ({c.failed_files} failed), issues: {issues}"
        )
    typer.echo(f"outliers marked: {report.outliers}")
    for line in report.warnings:
        typer.echo(f"warning: {line}")
    for line in report.critical:
        typer.echo(f"CRITICAL: {line}")
    if not report.ok:
        raise typer.Exit(1)


DEFAULT_DATA_SCENARIO = REPO_ROOT / "scenarios" / "kumluca-100.yaml"


def _crop_series(scenario: Path) -> tuple[list[CropSeries], ScenarioV2]:
    from citrus.data.datasets import CropSeries
    from citrus.simulation.scenario import load_scenario_v2

    sc = load_scenario_v2(scenario)
    crops = [
        CropSeries(code=c.code, name=f"{c.name} · {c.variety}", spec=c.market_series)
        for c in sc.crops
        if c.market_series is not None
    ]
    if not crops:
        raise typer.BadParameter(f"{scenario} has no crop with market_series")
    return crops, sc


@data_app.command("build")
def data_build(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with the crops' market_series"),
) -> None:
    """Write the AI datasets and their data cards to data/datasets/."""
    from citrus.data.datasets import build_all
    from citrus.db.session import session_scope

    crops, sc = _crop_series(scenario)
    out = get_settings().data_dir / "datasets"
    with session_scope() as s:
        built = build_all(s, out, crops, sc.prices, sc.weather.rule)
    for ds in built:
        typer.echo(f"{ds.name:<20} {len(ds.rows):>8} row(s)")
    typer.echo(f"written to {out}")


@data_app.command("baseline")
def data_baseline(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with the crops' market_series"),
) -> None:
    """Naive forecasts of the weekly real price per crop, scored on a temporal split."""
    from citrus.data.baseline import score
    from citrus.data.series import volume_price_elasticity, weekly_real_prices
    from citrus.db.session import session_scope

    crops, sc = _crop_series(scenario)
    typer.echo(f"{'crop':<14} {'model':<20} {'split':<11} {'n':>4} {'MAE TL/kg':>10} {'MAPE %':>7}")
    with session_scope() as s:
        for crop in crops:
            points = weekly_real_prices(
                s,
                crop.spec,
                base_month=sc.prices.base_month,
                min_weekly_volume_t=sc.prices.min_weekly_volume_t,
            )
            for r in score(crop.code, points):
                mae = f"{r.mae:.2f}" if r.mae is not None else "-"
                mape = f"{r.mape:.1f}" if r.mape is not None else "-"
                typer.echo(f"{r.crop:<14} {r.model:<20} {r.split:<11} {r.n:>4} {mae:>10} {mape:>7}")
            e = volume_price_elasticity(points)
            if e is not None:
                typer.echo(f"{crop.code:<14} volume->price elasticity (in-season weeks): {e:.2f}")


# ---------------------------------------------------------------------------- price feed (M5)

feed_app = typer.Typer(no_args_is_help=True, help="Signed price feed (mock oracle; local Anvil only).")
app.add_typer(feed_app, name="feed")

FEEDER_ANVIL_INDEX = 17  # contracts/script/DeployLocal.s.sol


@feed_app.command("publish")
def feed_publish(
    crop: int = typer.Option(..., help="Crop id"),
    grade: int = typer.Option(..., help="1 = A, 2 = B, 3 = C"),
    price_per_kg: str = typer.Option(..., help="Reference price in SIM per kg, e.g. 27.5"),
    note: str = typer.Option("", help="Free text stored in the evidence"),
    sync: bool = typer.Option(True, help="Also sync the Hal to the new price"),
) -> None:
    """Sign a reference price with the feeder account and relay it to the feed (today's SimClock day)."""
    from decimal import Decimal

    from citrus.data.series import wei_per_gram
    from citrus.db.session import get_engine
    from citrus.indexer.service import make_registry
    from citrus.oracle.feeder import Feeder, FeederError, Report

    settings = get_settings()
    registry = make_registry(settings)
    accounts = list(registry.w3.eth.accounts)  # Anvil's unlocked accounts
    feeder = Feeder(registry, get_engine(), accounts[FEEDER_ANVIL_INDEX], admin=accounts[0])
    day = registry.contract("SimClock").functions.today().call()
    price = wei_per_gram(Decimal(price_per_kg))
    evidence = {"kind": "manual", "crop": crop, "grade": grade, "day": day, "price_sim_per_kg": price_per_kg}
    if note:
        evidence["note"] = note
    source_hash = feeder.store_evidence(evidence)
    try:
        path = feeder.publish(Report(crop, grade, day, price, source_hash))
        if sync:
            feeder.sync_hal(crop, grade)
    except FeederError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    how = (
        "signed by the feeder"
        if path == "submit"
        else "written by the oracle admin (over the deviation limit)"
    )
    typer.echo(
        f"day {day}: crop {crop} grade {grade} = {price_per_kg} SIM/kg, {how}; sourceHash {source_hash}"
    )


if __name__ == "__main__":
    app()
