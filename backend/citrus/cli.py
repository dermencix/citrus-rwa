"""`citrus` command line: database, seed, indexer and API."""

import time
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer
from alembic import command
from alembic.config import Config

from citrus.config import BACKEND_ROOT, REPO_ROOT, Settings, get_settings

if TYPE_CHECKING:
    from citrus.chain.registry import Registry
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

    settings = get_settings()
    spec = load_scenario(scenario or settings.scenario_file)
    with session_scope() as s:
        seed_scenario(s, spec, settings.public_base_url)
    typer.echo(f"Seeded scenario {spec.name}: {len(spec.trees)} tree(s)")


def _checked_registry(settings: Settings) -> Registry:
    """Registry after the startup check: deployments file, ABIs, handlers, node. Fatal problems
    stop the command instead of indexing into silently wrong or missing data."""
    from citrus.chain.registry import DeploymentError
    from citrus.indexer.checks import startup_problems
    from citrus.indexer.service import make_registry

    try:
        registry = make_registry(settings)
    except DeploymentError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    problems = startup_problems(registry, settings)
    for p in problems:
        typer.echo(f"{'error' if p.fatal else 'warning'}: {p.message}", err=True)
    if any(p.fatal for p in problems):
        raise typer.Exit(1)
    return registry


@app.command()
def index(follow: bool = typer.Option(False, help="Keep polling for new blocks.")) -> None:
    """Ingest new chain events and update projections."""
    from citrus.db.session import get_engine
    from citrus.indexer.service import follow as follow_chain
    from citrus.indexer.service import index_once

    settings = get_settings()
    registry = _checked_registry(settings)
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
    from citrus.indexer.service import rebuild

    projected = rebuild(get_engine(), _checked_registry(get_settings()))
    typer.echo(f"Rebuilt projections from {projected} event(s)")


@app.command()
def verify(
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON instead of text."),
) -> None:
    """Compare projections with contract state at the indexed block; exit 1 on any difference.

    Differences are grouped (ownership, balance, capacity, authority, ...) and name the projection
    row and the last stored event of the object. Nothing is repaired.
    """
    import json

    from citrus.db.session import session_scope
    from citrus.indexer.verify import format_text, verify_report

    registry = _checked_registry(get_settings())
    with session_scope() as s:
        report = verify_report(s, registry)
    if as_json:
        typer.echo(json.dumps(report.to_json(), indent=2, ensure_ascii=False))
    else:
        for line in format_text(report):
            typer.echo(line)
        if report.status == "match":
            typer.echo("Projections match the chain")
    if report.status != "match":
        raise typer.Exit(1)


@app.command("stack-check")
def stack_check(
    keep_db: bool = typer.Option(False, "--keep-db", help="Keep the temporary database for inspection."),
) -> None:
    """M2 check on a throwaway stack: temporary DB + Anvil, migrate, deploy, M1 lifecycle, index,
    verify, rebuild, verify. Stops and drops everything it started; exit 1 on the first failure."""
    from citrus.devtools.stack_check import run_stack_check

    started = time.monotonic()
    steps = run_stack_check(get_settings(), keep_db=keep_db, log=typer.echo)
    failed = [s for s in steps if not s.ok]
    total = time.monotonic() - started
    if failed:
        typer.echo(f"stack check failed at '{failed[0].name}' ({total:.0f}s)")
        raise typer.Exit(1)
    typer.echo(f"stack check passed: {len(steps)} steps ({total:.0f}s)")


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
            if money.service_fees_paid:
                fees = format_sim(money.service_fees_paid)
                typer.echo(f"  el değiştirme · sözleşme ücreti {fees:>14}")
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
    until: int | None = typer.Option(
        None, min=0, help="Stop on this SimClock day (the clock ends there; continue in the web app)."
    ),
    policy: str | None = typer.Option(None, help="Override the harvest policy: naive | optimizer (M6.3)."),
    sale_order: str | None = typer.Option(
        None, help="Override the order sellers reach the Hal each day: key | fifo | shuffled."
    ),
) -> None:
    """Play a scenario on the local chain (deploy with SEED=false first), then index and check reports."""
    import json

    from citrus.db.session import get_engine, session_scope
    from citrus.domain import reports
    from citrus.indexer.service import index_once, make_registry
    from citrus.indexer.verify import verify as verify_db
    from citrus.simulation import operations
    from citrus.simulation.runner import Simulator
    from citrus.simulation.scenario import ScenarioV2, load_scenario_v2

    settings = get_settings()
    spec = load_scenario_v2(scenario)
    if seed is not None:
        spec = spec.model_copy(update={"seed": seed})
    if policy is not None:
        if policy not in ("naive", "optimizer"):
            typer.echo("--policy must be naive or optimizer", err=True)
            raise typer.Exit(2)
        data = spec.model_dump()
        data["harvest_policy"] = {**spec.policy.model_dump(), "kind": policy}
        spec = ScenarioV2.model_validate(data)
    if sale_order is not None:
        if sale_order not in ("key", "fifo", "shuffled"):
            typer.echo("--sale-order must be key, fifo or shuffled", err=True)
            raise typer.Exit(2)
        spec = spec.model_copy(update={"hal": spec.hal.model_copy(update={"sale_order": sale_order})})
    registry = make_registry(settings)
    engine = get_engine()
    simulator = Simulator(registry, engine, spec, log=typer.echo, settings=settings)
    result = simulator.run(until=until)
    kind = "tam koşu" if result.complete else f"kısmi koşu (istenen gün {result.requested_day})"
    typer.echo(
        f"simülasyon #{result.run_id}: {kind}, ulaşılan gün {result.final_day}, {result.transactions} işlem"
    )
    typer.echo(f"özet hash: {result.summary_hash}")
    for line in operations.summary_lines(result.operations):
        typer.echo(line)
    if any(result.feed_paths.values()):
        paths = result.feed_paths
        typer.echo(
            f"fiyat feed'i: {paths['submit']} imzalı rapor, {paths['admin']} rapor admin yolundan "
            "(sapma sınırını aştığı için)"
        )
    if result.complete:
        out = settings.data_dir / "plan" / "runs"
        out.mkdir(parents=True, exist_ok=True)
        order = spec.hal.sale_order or "key"
        suffix = "" if order == "key" else f"-{order}"  # key-order runs keep their M6.3 names
        path = out / f"{spec.name}-{spec.policy.kind}-{spec.seed}{suffix}.json"
        outcome = {**simulator.outcome(), "summary_hash": result.summary_hash, "run_id": result.run_id}
        path.write_text(json.dumps(outcome, indent=2, ensure_ascii=False), encoding="utf-8")
        typer.echo(f"sonuç: {path}")

    if result.exchange is not None and simulator.exchange is not None:
        # M7.6.4: the exchange's market quality over the run, the round as the clock.
        from citrus.exchange.metrics.measures import by_product
        from citrus.exchange.metrics.report import markdown

        tape, rounds = simulator.exchange.tape, str(spec.exchange.rounds_per_day if spec.exchange else 1)
        mm = result.exchange.get("participant")
        products = by_product(tape, horizons=(1.0, float(rounds)), participant=mm)
        table = markdown(tape, products, horizon=rounds)
        stem = settings.data_dir / "metrics" / f"simulate-{spec.name}-{spec.seed}"
        stem.parent.mkdir(parents=True, exist_ok=True)
        stem.with_suffix(".md").write_text(table, encoding="utf-8")
        stem.with_suffix(".json").write_text(json.dumps(result.exchange, indent=2), encoding="utf-8")
        grams = result.summary["totals"].get("exchange_grams", 0)
        typer.echo(table)
        typer.echo(f"borsa: {grams / 1000:,.1f} kg uzlaştı; ölçümler: {stem.with_suffix('.md')}")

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

DATA_SOURCES = ("halgov", "antalya", "weather", "weather-hourly", "cpi", "fx", "supply")


def _parse_day(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


@data_app.command("fetch")
def data_fetch(
    source: str = typer.Argument(
        ..., help="halgov, antalya, weather, weather-hourly, cpi, fx, supply or all"
    ),
    start: str | None = typer.Option(None, "--from", help="First day (YYYY-MM-DD); default: source start"),
    end: str | None = typer.Option(None, "--to", help="Last day (YYYY-MM-DD); default: today"),
    location: list[str] = typer.Option(
        ["kumluca", "finike", "mersin", "adana", "hatay"], help="Weather location(s)"
    ),
    hourly_location: list[str] = typer.Option(["kumluca"], help="Hourly weather location(s) (M6.2)"),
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
    failed: list[str] = []  # files that could not be fetched; the rest of the range is still fetched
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
                    r = fetch.fetch_weather(
                        store, client, loc, first or openmeteo.FIRST_DAY, _parse_day(end), today=today
                    )
                    typer.echo(f"weather {loc}: {r.summary()}")
                    failed += [f"weather {loc} {f}" for f in r.failed]
                continue
            elif name == "weather-hourly":
                for loc in hourly_location:
                    r = fetch.fetch_weather_hourly(
                        store,
                        client,
                        loc,
                        first or openmeteo.HOURLY_FIRST_DAY,
                        _parse_day(end),
                        today=today,
                        refresh=start is not None or end is not None,  # an explicit range is fetched again
                        log=typer.echo,
                    )
                    typer.echo(f"weather-hourly {loc}: {r.summary()}")
                    failed += [f"weather-hourly {f}" for f in r.failed]
                continue
            elif name == "fx":
                r = fetch.fetch_fx(store, client)
            elif name == "supply":
                r = fetch.fetch_supply(store, client)
            else:
                r = fetch.fetch_cpi(store, client)
            typer.echo(f"{name}: {r.summary()}")
            failed += [f"{name} {f}" for f in r.failed]
    except SourceError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    if failed:
        # Days without data are not failures; these are, and a plain rerun fetches them again.
        typer.echo(f"{len(failed)} failed (not cached, run again to retry):", err=True)
        for f in failed:
            typer.echo(f"  {f}", err=True)
        raise typer.Exit(1)


@data_app.command("ingest")
def data_ingest(
    source: str = typer.Argument(
        "all", help="halgov, antalya, weather, weather-hourly, cpi, fx, supply or all"
    ),
) -> None:
    """Parse cached raw files into Postgres (idempotent; unchanged files are skipped)."""
    from citrus.data.ingest import INGESTERS
    from citrus.data.store import RawStore
    from citrus.db.session import session_scope

    store = RawStore(get_settings().data_dir / "raw")
    keys = {
        "halgov": "halgov",
        "antalya": "antalya",
        "weather": "openmeteo",
        "weather-hourly": "openmeteo_hourly",
        "cpi": "tcmb",
        "fx": "ecb",
        "supply": "usda_psd",
    }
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
        CropSeries(code=c.code, name=f"{c.name} · {c.variety}", spec=c.market_series, note=c.market_note)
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
    """Naive forecasts of the weekly real price per crop, scored on a temporal split: each model on the
    weeks it can forecast, then both on the weeks both can (with each model's coverage)."""
    from citrus.data.baseline import MODELS, score, score_common
    from citrus.data.series import volume_price_elasticity, weekly_real_prices
    from citrus.db.session import session_scope

    def num(v: float | None, fmt: str) -> str:
        return format(v, fmt) if v is not None else "-"

    crops, sc = _crop_series(scenario)
    common = []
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
                typer.echo(
                    f"{r.crop:<14} {r.model:<20} {r.split:<11} {r.n:>4} "
                    f"{num(r.mae, '.2f'):>10} {num(r.mape, '.1f'):>7}"
                )
            e = volume_price_elasticity(points)
            if e is not None:
                typer.echo(f"{crop.code:<14} volume->price elasticity (in-season weeks): {e:.2f}")
            common += score_common(crop.code, points)
    a, b = MODELS  # last_week, same_week_last_year
    typer.echo("")
    typer.echo(
        "On common weeks (both models forecast them); coverage = share of the split's in-season weeks "
        "each model can forecast."
    )
    typer.echo(
        f"{'crop':<14} {'split':<11} {'weeks':>5} {'cov LW %':>8} {'cov LY %':>8} {'n_common':>8} "
        f"{'MAE LW':>7} {'MAE LY':>7} {'MAPE LW':>7} {'MAPE LY':>7}"
    )
    for c in common:
        typer.echo(
            f"{c.crop:<14} {c.split:<11} {c.weeks:>5} {c.coverage[a]:>8.1f} {c.coverage[b]:>8.1f} "
            f"{c.n_common:>8} {num(c.mae[a], '.2f'):>7} {num(c.mae[b], '.2f'):>7} "
            f"{num(c.mape[a], '.1f'):>7} {num(c.mape[b], '.1f'):>7}"
        )
    typer.echo("LW = last_week, LY = same_week_last_year; MAE in base-month TL/kg.")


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
    admin_override: bool = typer.Option(
        False, "--admin-override", help="Let the oracle admin write a price over the deviation limit"
    ),
    reason: str = typer.Option(
        "", help="Why the override (required with --admin-override; kept in the evidence)"
    ),
) -> None:
    """Sign a reference price with the feeder account and relay it to the feed (today's SimClock day).
    A price over the feed's deviation limit is refused unless --admin-override and --reason are given."""
    from decimal import Decimal

    from citrus.data.series import wei_per_gram
    from citrus.oracle.feeder import FeederError, Report

    reason = reason.strip()
    if admin_override and not reason:
        typer.echo("error: --admin-override needs --reason", err=True)
        raise typer.Exit(1)
    if reason and not admin_override:
        typer.echo("error: --reason only goes with --admin-override", err=True)
        raise typer.Exit(1)
    try:
        feeder = _feeder()
    except FeederError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    day = feeder.today()
    price = wei_per_gram(Decimal(price_per_kg))
    over_limit = not feeder.within_deviation(Report(crop, grade, day, price, "0x" + "00" * 32))
    if over_limit and not admin_override:
        typer.echo(
            f"error: {price_per_kg} SIM/kg is over the feed's deviation limit for crop {crop} grade {grade}; "
            'nothing was published. To let the oracle admin write it: --admin-override --reason "..."',
            err=True,
        )
        raise typer.Exit(1)
    evidence: dict[str, object] = {
        "kind": "manual",
        "crop": crop,
        "grade": grade,
        "day": day,
        "price_sim_per_kg": price_per_kg,
    }
    if note:
        evidence["note"] = note
    if over_limit:
        evidence["admin_override"] = {"reason": reason}  # traceable through the report's sourceHash
    source_hash = feeder.store_evidence(evidence)
    try:
        path = feeder.publish(Report(crop, grade, day, price, source_hash), admin_reason=reason or None)
    except FeederError as exc:
        typer.echo(f"error: nothing was published: {exc}", err=True)
        raise typer.Exit(1) from exc
    if path == "submit":
        how = "signed by the feeder"
        if admin_override:
            how += " (within the deviation limit: the override was not needed and not used)"
    else:
        how = f"written by the oracle admin over the deviation limit, reason: {reason}"
    # The report is on chain now, whatever happens to the sync: say so before trying it.
    typer.echo(
        f"published: day {day}, crop {crop} grade {grade} = {price_per_kg} SIM/kg, {how}; "
        f"tx {feeder.last_tx}; sourceHash {source_hash}"
    )
    if sync:
        _feed_sync(feeder, crop, grade, published_day=day)


def _feeder() -> Any:
    """The local feeder actor (Anvil accounts 17 and 0; no keys). Raises FeederError off 31337."""
    from citrus.db.session import get_engine
    from citrus.indexer.service import make_registry
    from citrus.oracle.feeder import Feeder

    registry = make_registry(get_settings())
    accounts = list(registry.w3.eth.accounts)  # Anvil's unlocked accounts
    return Feeder(registry, get_engine(), accounts[FEEDER_ANVIL_INDEX], admin=accounts[0])


def _feed_sync(feeder: Any, crop: int, grade: int, *, published_day: int | None = None) -> None:
    """Syncs the Hal to the feed's latest (crop, grade) price; on failure explains and exits 1."""
    from citrus.oracle.feeder import FeederError

    try:
        tx = feeder.sync_hal(crop, grade)
    except FeederError as exc:
        if published_day is not None:
            typer.echo(
                f"error: the price is on the feed (day {published_day}), but the Hal was not synced: {exc}. "
                "Do not publish it again (the feed takes one report per day); once the cause is fixed, "
                f"run: citrus feed sync --crop {crop} --grade {grade}",
                err=True,
            )
        else:
            typer.echo(f"error: the Hal was not synced: {exc}", err=True)
        raise typer.Exit(1) from exc
    price, day, source_hash = feeder.latest(crop, grade)
    typer.echo(
        f"Hal synced: crop {crop} grade {grade} reference {feeder.hal_reference(crop, grade)} wei/g "
        f"= feed price of day {day} ({price} wei/g, sourceHash {source_hash}); tx {tx}"
    )


@feed_app.command("sync")
def feed_sync(
    crop: int = typer.Option(..., help="Crop id"),
    grade: int = typer.Option(..., help="1 = A, 2 = B, 3 = C"),
) -> None:
    """Sync the Hal to the feed's latest price for one crop and grade (the second step of `feed
    publish`, on its own: e.g. after the sync failed). Local Anvil only."""
    from citrus.oracle.feeder import FeederError

    try:
        feeder = _feeder()
    except FeederError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    _feed_sync(feeder, crop, grade)


# ---------------------------------------------------------------------------- spot exchange (M7.4)


@app.command()
def settle(follow: bool = typer.Option(False, help="Keep running rounds.")) -> None:
    """Bridge chain state to the matching engine and settle its fills (local Anvil only, account 18)."""
    import logging

    from citrus.db.session import get_engine
    from citrus.exchange.engine_client import EngineClient, EngineError
    from citrus.exchange.settler import SETTLER_ANVIL_INDEX, SettleError, Settler, settle_lock
    from citrus.exchange.settler import follow as follow_settle

    settings = get_settings()
    registry = _checked_registry(settings)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    db = get_engine()
    client = EngineClient(settings.engine_url, settings.engine_timeout_seconds)
    try:
        settler = Settler(registry, db, client, list(registry.w3.eth.accounts)[SETTLER_ANVIL_INDEX])
        with settle_lock(db, registry.deployment.chain_id):
            if follow:
                follow_settle(settler, settings.poll_interval_seconds)
            else:
                typer.echo(str(settler.run_once()))
    except (SettleError, EngineError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc


exchange_app = typer.Typer(no_args_is_help=True, help="The spot exchange (M7.4+).")
app.add_typer(exchange_app, name="exchange")


@exchange_app.command("metrics")
def exchange_metrics(
    days: int = typer.Option(7, help="The last N sim days (0: all of the engine's log)"),
    as_json: bool = typer.Option(False, "--json", help="Print the measures as JSON."),
    out: Path | None = typer.Option(None, help="Write the Markdown report and JSON here (a stem)"),
) -> None:
    """Market quality of the live exchange (M7.6.3): spread, depth, cost of size, effective and
    realized spreads, slippage, settlement latency; from the engine's log and the operator's fills."""
    import json
    from datetime import UTC, datetime

    from citrus.api.deps import today
    from citrus.db.session import session_scope
    from citrus.exchange.metrics.live import live_quality

    with session_scope() as s:
        tape, quality = live_quality(s, today=today(s), days=days or None, now=datetime.now(UTC))
    if as_json:
        typer.echo(json.dumps(quality, indent=2, ensure_ascii=False))
        return
    typer.echo(f"window: day {quality['since_day'] or 0}..{quality['today']}, unit {tape.unit}")
    horizon = f"{quality['horizons'][-1]:g}"
    _show_metrics(tape, quality, horizon=horizon, out=out)


@app.command("exchange-reset", hidden=True)
def exchange_reset() -> None:
    """Empties engine_log and the operator's tables (dev-reset, local chain only). Restart the engine."""
    from citrus.db.session import get_engine
    from citrus.exchange.settler import reset_exchange

    if get_settings().chain_id != 31337:
        typer.echo("error: exchange-reset only runs against a local Anvil chain (31337)", err=True)
        raise typer.Exit(1)
    reset_exchange(get_engine())
    typer.echo("engine_log, spot_fills, spot_settle_batches and exchange_bridge_state emptied")


# ---------------------------------------------------------------------------- exchange bots (M7.6)

bots_app = typer.Typer(no_args_is_help=True, help="Exchange bots (local Anvil only; M7.6).")
app.add_typer(bots_app, name="bots")


def _mm_runner(params_file: Path | None = None) -> Any:
    """The market maker on Anvil account 19, sending orders to the API (no keys)."""
    import yaml

    from citrus.bots.params import MarketMakerParams
    from citrus.bots.runner import MM_ANVIL_INDEX, ApiClient, BotError, MarketMakerRunner

    settings = get_settings()
    registry = _checked_registry(settings)
    try:
        params = MarketMakerParams()
        if params_file is not None:
            params = MarketMakerParams.from_mapping(
                yaml.safe_load(params_file.read_text(encoding="utf-8")) or {}
            )
        accounts = list(registry.w3.eth.accounts)
        if len(accounts) <= MM_ANVIL_INDEX:
            raise BotError(
                f"the node has {len(accounts)} unlocked accounts; the market maker is #{MM_ANVIL_INDEX}"
            )
        runner = MarketMakerRunner(
            registry,
            ApiClient(settings.bot_api_url),
            accounts[MM_ANVIL_INDEX],
            params,
            fee_bps=settings.exchange_fee_bps,
        )
        runner.check()
    except (BotError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    return runner


@bots_app.command("mm-setup")
def bots_mm_setup(
    capital: str = typer.Option(
        "100000", help="SIM the market maker should hold (topped up by an admin mint)"
    ),
) -> None:
    """Approvals (SIM for the exchange, harvest tokens for the exchange and the Hal) and capital.
    Only sends what is missing."""
    from decimal import Decimal

    from citrus.chain.actor import TxReverted

    runner = _mm_runner()
    try:
        done = runner.setup(int(Decimal(capital) * 10**18), next(iter(runner.w3.eth.accounts)))
    except TxReverted as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    for line in done or ["nothing to do: approvals and capital are in place"]:
        typer.echo(line)


@bots_app.command("mm")
def bots_mm(
    follow: bool = typer.Option(False, help="Keep running rounds."),
    as_json: bool = typer.Option(False, "--json", help="Print each round as JSON."),
    params: Path | None = typer.Option(None, help="YAML file overriding MarketMakerParams fields"),
    interval: float | None = typer.Option(None, help="Seconds between rounds (default: poll interval)"),
) -> None:
    """Quote the active lots around the Hal reference (M7.6.1): one round, or --follow."""
    import json
    import logging

    from citrus.bots.runner import ApiRefused, ApiUnavailable, BotError, RoundReport, bot_lock
    from citrus.bots.runner import follow as follow_rounds
    from citrus.db.session import get_engine

    runner = _mm_runner(params)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    def show(report: RoundReport) -> None:
        typer.echo(json.dumps(report.to_json(), ensure_ascii=False) if as_json else str(report))
        if not as_json:
            for note in report.notes:
                typer.echo(f"  · {note}")

    try:
        with bot_lock(get_engine(), runner.registry.deployment.chain_id, runner.account):
            if follow:
                follow_rounds(runner, interval or get_settings().poll_interval_seconds, on_round=show)
            else:
                show(runner.run_once())
    except (BotError, ApiUnavailable, ApiRefused) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc


@bots_app.command("mm-cancel-all")
def bots_mm_cancel_all(
    chain: bool = typer.Option(False, help="Also void every signed order on chain (incrementEpoch)."),
) -> None:
    """Cancel the market maker's open orders in the engine (and, with --chain, on chain)."""
    from citrus.bots.runner import ApiRefused, ApiUnavailable

    runner = _mm_runner()
    try:
        typer.echo(f"cancelled {runner.cancel_all()} order(s) in the engine")
    except (ApiUnavailable, ApiRefused) as exc:
        typer.echo(f"error: {exc}", err=True)
        if not chain:
            raise typer.Exit(1) from exc
    if chain:
        typer.echo(f"new epoch on chain; tx {runner.cancel_all_on_chain()}")


DEFAULT_BOTS_CONFIG = REPO_ROOT / "scenarios" / "bots" / "dev.yaml"
DEFAULT_SANDBOX_CONFIG = REPO_ROOT / "scenarios" / "bots" / "sandbox.yaml"


def _fleet(config: Path, names: list[str]) -> Any:
    """The bots of a config file on this node (local Anvil only, no keys)."""
    from citrus.bots.client import BotError
    from citrus.bots.fleet import Fleet, load_config, only

    settings = get_settings()
    registry = _checked_registry(settings)
    try:
        fleet = Fleet(
            registry,
            only(load_config(config), names),
            api_url=settings.bot_api_url,
            fee_bps=settings.exchange_fee_bps,
        )
        fleet.check()
    except (BotError, ValueError, OSError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    return fleet


@bots_app.command("setup")
def bots_setup(
    config: Path = typer.Option(DEFAULT_BOTS_CONFIG, help="Bot config (YAML)"),
    bot: list[str] = typer.Option([], "--bot", help="Only these bots (repeatable)"),
) -> None:
    """Approvals and capital (`capital_sim`) of every bot in the config. Only sends what is missing."""
    from citrus.chain.actor import TxReverted

    fleet = _fleet(config, bot)
    try:
        done = fleet.setup(next(iter(fleet.registry.w3.eth.accounts)))
    except TxReverted as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    for name, lines in done.items():
        typer.echo(f"{name}: {'; '.join(lines) if lines else 'nothing to do'}")


@bots_app.command("run")
def bots_run(
    config: Path = typer.Option(DEFAULT_BOTS_CONFIG, help="Bot config (YAML)"),
    bot: list[str] = typer.Option([], "--bot", help="Only these bots (repeatable)"),
    follow: bool = typer.Option(False, help="Keep running rounds."),
    as_json: bool = typer.Option(False, "--json", help="Print each bot's round as JSON."),
    interval: float | None = typer.Option(None, help="Seconds between rounds (default: poll interval)"),
    notes: bool = typer.Option(False, help="Also print why bots did not trade."),
) -> None:
    """Run the market maker and the trader bots of a config, in turn, in one process (M7.6.2)."""
    import json
    import logging

    from citrus.bots.client import ApiRefused, ApiUnavailable, BotError, RoundReport
    from citrus.bots.fleet import follow as follow_rounds
    from citrus.db.session import get_engine

    fleet = _fleet(config, bot)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    def show(reports: list[RoundReport]) -> None:
        for report in reports:
            typer.echo(json.dumps(report.to_json(), ensure_ascii=False) if as_json else str(report))
            if notes and not as_json:
                for note in report.notes:
                    typer.echo(f"  - {note}")

    try:
        with fleet.locks(get_engine()):
            if follow:
                follow_rounds(fleet, interval or get_settings().poll_interval_seconds, on_round=show)
            else:
                show(fleet.run_once())
    except (BotError, ApiUnavailable, ApiRefused) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc


@bots_app.command("cancel-all")
def bots_cancel_all(
    config: Path = typer.Option(DEFAULT_BOTS_CONFIG, help="Bot config (YAML)"),
    bot: list[str] = typer.Option([], "--bot", help="Only these bots (repeatable)"),
    chain: bool = typer.Option(False, help="Also void every signed order on chain (incrementEpoch)."),
) -> None:
    """Cancel the bots' open orders in the engine (and, with --chain, on chain)."""
    from citrus.bots.client import ApiRefused, ApiUnavailable

    fleet = _fleet(config, bot)
    try:
        for name, n in fleet.cancel_all().items():
            typer.echo(f"{name}: cancelled {n} order(s) in the engine")
    except (ApiUnavailable, ApiRefused) as exc:
        typer.echo(f"error: {exc}", err=True)
        if not chain:
            raise typer.Exit(1) from exc
    if chain:
        for name, tx in fleet.cancel_all_on_chain().items():
            typer.echo(f"{name}: new epoch on chain; tx {tx}")


def _show_metrics(tape: Any, quality: dict[str, Any], *, horizon: str, out: Path | None) -> None:
    """Prints the market quality table (and writes it with the JSON next to `out`)."""
    import json

    from citrus.exchange.metrics.measures import by_product
    from citrus.exchange.metrics.report import markdown

    kwargs: dict[str, Any] = (
        {"horizons": tuple(float(h) for h in quality["products"][0]["realized"])}
        if quality["products"]
        else {}
    )
    if quality.get("participant"):
        kwargs["participant"] = quality["participant"]  # §19: the market maker's presence and obligation
    table = markdown(tape, by_product(tape, **kwargs), horizon=horizon)
    typer.echo(table)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.with_suffix(".md").write_text(table, encoding="utf-8")
        out.with_suffix(".json").write_text(
            json.dumps(quality, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        typer.echo(f"written: {out.with_suffix('.md')}, {out.with_suffix('.json')}")


@bots_app.command("sandbox")
def bots_sandbox(
    config: Path = typer.Option(DEFAULT_SANDBOX_CONFIG, help="Sandbox config (YAML: market + bots)"),
    days: int | None = typer.Option(None, help="Days to run (default: the config's)"),
    seed: int | None = typer.Option(None, help="Seed (default: the config's)"),
    as_json: bool = typer.Option(False, "--json", help="Print the summary as JSON."),
    metrics: bool = typer.Option(False, help="Also measure the market's quality (M7.6.3)."),
    out: Path | None = typer.Option(
        None, help="With --metrics: write the Markdown report and JSON here (a stem)"
    ),
) -> None:
    """Run the bots in the in-memory exchange (no chain, no API): seeded and fast (M7.6.2)."""
    import json

    import yaml

    from citrus.bots.sandbox import SandboxError, parse_sandbox

    try:
        sb = parse_sandbox(yaml.safe_load(config.read_text(encoding="utf-8")) or {}, seed=seed, days=days)
        summary = sb.run().summary()
    except (SandboxError, ValueError, OSError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    quality = sb.metrics() if metrics else None
    if as_json:
        typer.echo(
            json.dumps({**summary, "metrics": quality} if quality else summary, indent=2, ensure_ascii=False)
        )
        return
    if quality is not None:
        _show_metrics(sb.tape_now(), quality, horizon=str(sb.config.rounds_per_day), out=out)
    for key, value in summary.items():
        if key == "pnl_sim":
            typer.echo("pnl (SIM, marked at the reference):")
            for name, pnl in value.items():
                typer.echo(f"  {name:<16} {pnl:>12,.2f}")
        elif key == "consumers":
            typer.echo("consumers (bought, average price):")
            for name, c in value.items():
                avg = c["avg_price_sim_per_kg"]
                typer.echo(f"  {name:<16} {c['bought_kg']:>9,.1f} kg  {avg or 0:>7.2f} SIM/kg")
        else:
            typer.echo(f"{key:<22} {value}")


DEFAULT_STRESS_DIR = REPO_ROOT / "scenarios" / "bots" / "stress"


@bots_app.command("stress")
def bots_stress(
    directory: Path = typer.Option(DEFAULT_STRESS_DIR, "--dir", help="Stress scenarios (YAML)"),
    seeds: int = typer.Option(4, help="Seeds per scenario (1..N)"),
    only: list[str] = typer.Option([], "--only", help="Only these scenarios (repeatable)"),
    days: int | None = typer.Option(None, help="Days to run (default: each scenario's)"),
    out: Path | None = typer.Option(None, help="Report stem (default: data/metrics/stress)"),
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON."),
) -> None:
    """The sandbox stress set (M7.6.4): low liquidity, heavy flow, price shocks, an operator outage.
    Strict: every decision is checked; exit 1 if a check fails."""
    import json

    from citrus.bots.stress import markdown, run_set, scenario_files

    if seeds < 1:
        typer.echo("error: --seeds must be at least 1", err=True)
        raise typer.Exit(1)
    try:
        files = scenario_files(directory, only or None)
        report = run_set(files, list(range(1, seeds + 1)), days)
    except (ValueError, OSError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    data = report.to_json()
    text = markdown(report)
    stem = out if out is not None else get_settings().data_dir / "metrics" / "stress"
    stem.parent.mkdir(parents=True, exist_ok=True)
    stem.with_suffix(".md").write_text(text, encoding="utf-8")
    stem.with_suffix(".json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False) if as_json else text)
    if not as_json:
        typer.echo(f"written: {stem.with_suffix('.md')}, {stem.with_suffix('.json')}")
    if not report.ok:
        raise typer.Exit(1)


# ---------------------------------------------------------------------------- price forecasts (M6.1)

ml_app = typer.Typer(no_args_is_help=True, help="Price forecasts and their evaluation (ADR-0004).")
app.add_typer(ml_app, name="ml")


def _split(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


@ml_app.command("run")
def ml_run(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with the crops' market_series"),
    seed: int = typer.Option(0, help="CatBoost random seed"),
    groups: str | None = typer.Option(
        None, help="Feature groups, comma separated (base is always on); default: DEFAULT_GROUPS"
    ),
) -> None:
    """Train every model at every cutoff, evaluate on rolling origins, store forecasts and model cards."""
    from dataclasses import asdict

    from citrus.db.session import session_scope
    from citrus.ml import evaluate, report, store
    from citrus.ml.features import DEFAULT_GROUPS
    from citrus.simulation.scenario import load_scenario_v2

    sc = load_scenario_v2(scenario)
    with session_scope() as s:
        crops, ctx, data_hash = store.load_inputs(s, sc)
    ctx = ctx.with_groups(_split(groups) if groups is not None else DEFAULT_GROUPS)
    typer.echo(
        f"{len(crops)} crop(s), groups {'+'.join(ctx.groups)}, data {data_hash[:18]}…; "
        "training (a few minutes)"
    )
    ev = evaluate.run(crops, ctx, data_hash=data_hash, seed=seed)
    with session_scope() as s:
        evaluation_id = store.save(s, ev)
    metrics = [asdict(m) for m in ev.metrics]
    selected = {str(h): f for h, f in ev.selected.items()}
    out = get_settings().data_dir / "ml"
    report.write_outputs(out, metrics, selected, ev.config, data_hash, ev.forecasts)
    for line in report.summary_lines(metrics, selected):
        typer.echo(line)
    typer.echo(f"evaluation #{evaluation_id}: {len(ev.forecasts)} forecast(s); model cards in {out}")


@ml_app.command("ablation")
def ml_ablation(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with the crops' market_series"),
    seed: int = typer.Option(0, help="CatBoost random seed"),
    sets: str = typer.Option(
        "base;base,region;base,fx;base,supply;base,market;base,region,fx,supply,market",
        help="Feature group sets to compare, separated by ';'",
    ),
    families: str = typer.Option("naive_seasonal,ridge_resid,catboost_resid", help="Model families"),
) -> None:
    """Which data helps: the same evaluation per feature-group set (nothing is stored). Choose on the
    validation column; test and holdout are for reporting."""
    from citrus.db.session import session_scope
    from citrus.ml import evaluate, report, store
    from citrus.simulation.scenario import load_scenario_v2

    sc = load_scenario_v2(scenario)
    with session_scope() as s:
        crops, ctx, data_hash = store.load_inputs(s, sc)
    results: list[tuple[str, evaluate.Evaluation]] = []
    for group_set in sets.split(";"):
        names = _split(group_set)
        label = "+".join(ctx.with_groups(names).groups)
        typer.echo(f"… {label}")
        ev = evaluate.run(
            crops, ctx.with_groups(names), data_hash=data_hash, seed=seed, families=_split(families)
        )
        results.append((label, ev))
    lines = report.ablation_lines(results)
    for line in lines:
        typer.echo(line)
    out = get_settings().data_dir / "ml"
    out.mkdir(parents=True, exist_ok=True)
    (out / "ablation.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    typer.echo(f"written to {out / 'ablation.txt'}")


@ml_app.command("cpi-lag")
def ml_cpi_lag(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with the crops' market_series"),
    seed: int = typer.Option(0, help="CatBoost random seed"),
) -> None:
    """Experiment: the stored series against one deflated only with the CPI published by each week's
    decision day (nothing is stored; writes data/ml/cpi-lag.txt). Choose on validation only."""
    from citrus.data.series import cpi_by_month, weekly_real_prices
    from citrus.db.session import session_scope
    from citrus.ml import cpi_lag, evaluate, store
    from citrus.ml.features import DEFAULT_GROUPS, CropWeeks
    from citrus.simulation.scenario import load_scenario_v2

    sc = load_scenario_v2(scenario)
    with session_scope() as s:
        s.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        crops, ctx, data_hash = store.load_inputs(s, sc)
        cpi = cpi_by_month(s)
        realtime = [
            CropWeeks.from_points(
                c.code,
                cpi_lag.realtime_points(
                    weekly_real_prices(
                        s,
                        c.market_series,
                        base_month=sc.prices.base_month,
                        min_weekly_volume_t=sc.prices.min_weekly_volume_t,
                    ),
                    cpi,
                    sc.prices.base_month,
                ),
            )
            for c in sc.crops
            if c.market_series is not None
        ]
    ctx = ctx.with_groups(DEFAULT_GROUPS)
    typer.echo("… stored series")
    final = evaluate.run(crops, ctx, data_hash=data_hash, seed=seed)
    typer.echo("… real-time CPI series")
    rt = evaluate.run(realtime, cpi_lag.realtime_context(ctx, realtime), data_hash=data_hash, seed=seed)
    lines = cpi_lag.report_lines(
        cpi_lag.compare(final, rt, final.selected),
        final.selected,
        rt.selected,
        cpi_lag.series_gap(crops, realtime),
    )
    for line in lines:
        typer.echo(line)
    out = get_settings().data_dir / "ml"
    out.mkdir(parents=True, exist_ok=True)
    (out / "cpi-lag.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    typer.echo(f"written to {out / 'cpi-lag.txt'}")


@ml_app.command("report")
def ml_report() -> None:
    """Print the latest stored evaluation."""
    from citrus.db.session import session_scope
    from citrus.ml import report, store

    with session_scope() as s:
        ev = store.latest(s)
        if ev is None:
            typer.echo("no evaluation yet; run `citrus ml run`", err=True)
            raise typer.Exit(1)
        typer.echo(f"evaluation #{ev.id} ({ev.created_at:%Y-%m-%d %H:%M}), data {ev.data_hash[:18]}…")
        for line in report.summary_lines(ev.metrics, ev.selected):
            typer.echo(line)


risk_app = typer.Typer(no_args_is_help=True, help="Harvest risk rules (M6.2, ADR-0005).")
app.add_typer(risk_app, name="risk")


def _risk_setup(scenario: Path) -> tuple[ScenarioV2, Any]:
    from citrus.db.session import session_scope
    from citrus.risk.store import load_archive
    from citrus.simulation.scenario import load_scenario_v2

    sc = load_scenario_v2(scenario)
    if sc.harvest_risk is None:
        typer.echo(f"{scenario.name}: no harvest_risk section", err=True)
        raise typer.Exit(1)
    with session_scope() as s:
        archive = load_archive(s, sc.weather.location)
    return sc, archive


def _write_report(name: str, lines: list[str]) -> None:
    out = get_settings().data_dir / "risk"
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    typer.echo(f"written to {out / name}")


@risk_app.command("sensitivity")
def risk_sensitivity(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with a harvest_risk section"),
    crop: list[str] = typer.Option([], help="Crop code(s); default: every crop with a profile"),
    samples: int = typer.Option(1024, help="Sobol base sample size N (cost: N x (k + 2) runs)"),
    last_year: int = typer.Option(2024, help="Last marketing year in the sweep"),
    seed: int = typer.Option(0, help="Sobol sampling seed"),
) -> None:
    """Tornado and Sobol indices of the rule parameters over past years (nothing is stored)."""
    import numpy as np
    from numpy.random import default_rng

    from citrus.risk import calendar, sensitivity
    from citrus.risk.params import swept
    from citrus.risk.report import CropSensitivity, sensitivity_lines
    from citrus.simulation.model import grade_probabilities

    sc, archive = _risk_setup(scenario)
    assert sc.harvest_risk is not None
    base = np.asarray(grade_probabilities(1.0))
    results = []
    for c in sc.crops:
        p = sc.harvest_risk.params(c.code)
        if p is None or (crop and c.code not in crop):
            continue
        first = calendar.first_offset(p, c.harvest_window)
        temps, rain, years = calendar.stack(
            archive, calendar.reference_years(last_year + 1), first, c.harvest_window[1]
        )
        start = c.harvest_window[0] - first

        def g(q: Any, temps: Any = temps, rain: Any = rain, start: int = start) -> float:
            return sensitivity.outcome(q, temps, rain, start, base)

        names = swept(p)
        typer.echo(f"… {c.code}: {len(years)} year(s), {len(names)} parameter(s)")
        bars = sensitivity.tornado(p, names, g)
        sob = sensitivity.model_sobol(p, names, g, samples, default_rng(seed))
        results.append(CropSensitivity(c.code, sc.harvest_risk.crops[c.code], years, g(p), bars, sob))
    lines = sensitivity_lines(results)
    for line in lines:
        typer.echo(line)
    _write_report("sensitivity.md", lines)


@risk_app.command("check")
def risk_check(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with a harvest_risk section"),
    first_year: int = typer.Option(1990, help="First marketing year compared"),
) -> None:
    """Rank correlation of the weather signals with detrended national production (USDA PSD)."""
    from sqlalchemy import select

    from citrus.data.series import season_features, weather_factor
    from citrus.data.sources.openmeteo import PRODUCING_REGIONS
    from citrus.db.models import SupplyAnnual
    from citrus.db.session import session_scope
    from citrus.risk import calendar, check
    from citrus.risk.rules import path
    from citrus.simulation.model import grade_probabilities

    sc, archive = _risk_setup(scenario)
    assert sc.harvest_risk is not None
    years = list(range(first_year, 2026))
    with session_scope() as s:
        production: dict[str, dict[int, float]] = {}
        for commodity, year, value in s.execute(
            select(SupplyAnnual.commodity, SupplyAnnual.market_year, SupplyAnnual.value_kt).where(
                SupplyAnnual.attribute == "production"
            )
        ):
            production.setdefault(commodity, {})[year] = float(value)
        factors: dict[int, list[float]] = {}
        for loc in PRODUCING_REGIONS:
            for f in season_features(s, loc, years):
                if f.complete:
                    factors.setdefault(f.year, []).append(weather_factor(f, sc.weather.rule))
    factor = {y: sum(v) / len(v) for y, v in factors.items() if len(v) == len(PRODUCING_REGIONS)}
    results = []
    seen: set[str] = set()
    for c in sc.crops:
        p = sc.harvest_risk.params(c.code)
        commodity = c.market_series.supply if c.market_series else None
        if p is None or commodity is None or commodity in seen or commodity not in production:
            continue
        seen.add(commodity)
        first = calendar.first_offset(p, c.harvest_window)
        temps, rain, used = calendar.stack(archive, years, first, c.harvest_window[1])
        values = (
            path(p, temps, rain, c.harvest_window[0] - first, grade_probabilities(1.0), float("inf"))
            .value()
            .mean(axis=1)
        )
        rule_value = {y: float(v) for y, v in zip(used, values, strict=True)}
        results.append(
            check.compare(
                commodity,
                sc.harvest_risk.crops[c.code],
                production[commodity],
                factor,
                rule_value,
                first_year,
            )
        )
    lines = check.report_lines(results)
    for line in lines:
        typer.echo(line)
    _write_report("check.md", lines)


@risk_app.command("calendar")
def risk_calendar(
    location: str = typer.Option("kumluca", help="Weather location"),
    last_year: int = typer.Option(2024, help="Last marketing year averaged"),
) -> None:
    """Weekly frost, rain and heat probabilities (marketing-year weeks from 1 September)."""
    from sqlalchemy import select

    from citrus.db.models import WeatherDaily
    from citrus.db.session import session_scope
    from citrus.risk.calendar import reference_years, weekly_calendar
    from citrus.risk.report import calendar_lines

    with session_scope() as s:
        daily = {
            d: (
                None if a is None else float(a),
                None if b is None else float(b),
                None if r is None else float(r),
            )
            for d, a, b, r in s.execute(
                select(
                    WeatherDaily.day, WeatherDaily.tmax, WeatherDaily.tmin, WeatherDaily.precipitation
                ).where(WeatherDaily.location == location)
            )
        }
    years = reference_years(last_year + 1)
    lines = calendar_lines(location, years, weekly_calendar(daily, years))
    for line in lines:
        typer.echo(line)


plan_app = typer.Typer(no_args_is_help=True, help="Harvest planning: mean-CVaR split (M6.3, ADR-0006).")
app.add_typer(plan_app, name="plan")


def _plan_cases(scenario: Path, crops: list[str]) -> tuple[ScenarioV2, Any, list[Any]]:
    from citrus.db.session import session_scope
    from citrus.plan.backtest import CropCase
    from citrus.plan.store import load_inputs

    sc, _ = _risk_setup(scenario)
    assert sc.harvest_risk is not None
    chosen = [
        c
        for c in sc.crops
        if sc.harvest_risk.params(c.code) is not None
        and c.market_series is not None
        and (not crops or c.code in crops)
    ]
    if not chosen:
        typer.echo("no crop with both a risk profile and a market series", err=True)
        raise typer.Exit(1)
    with session_scope() as s:
        inputs = load_inputs(s, sc, chosen)
    cases = []
    for c in chosen:
        p = sc.harvest_risk.params(c.code)
        assert p is not None
        cases.append(
            CropCase(
                code=c.code,
                params=p,
                window=c.harvest_window,
                plan_deadline_offset=c.plan_deadline_offset,
                seasonal_amplitude=c.reference_price.seasonal_amplitude,
                points=inputs.points[c.id],
            )
        )
    return sc, inputs.archive, cases


def _plan_write(name: str, lines: list[str]) -> None:
    out = get_settings().data_dir / "plan"
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    typer.echo(f"written to {out / name}")


@plan_app.command("season")
def plan_season(
    crop: str = typer.Option(..., help="Crop code, e.g. VALENCIA"),
    year: int = typer.Option(..., help="Real marketing year of the decision (1 Sep year .. 31 Aug year+1)"),
    lam: float = typer.Option(0.5, "--lambda", help="Risk aversion lambda"),
    alpha: float = typer.Option(0.9, help="CVaR level"),
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with harvest_risk and market series"),
) -> None:
    """One season's decision as of its opening date: weekly E and CVaR, the frontier, the split."""
    from datetime import timedelta

    from citrus.plan import cvar, scenarios
    from citrus.plan.backtest import decision_for
    from citrus.plan.report import season_lines
    from citrus.simulation.model import grade_probabilities

    sc, archive, cases = _plan_cases(scenario, [crop])
    assert sc.harvest_risk is not None
    case = cases[0]
    decision = decision_for(case, year)
    sset = scenarios.build(
        archive,
        case.points,
        case.params,
        decision,
        base_grades=grade_probabilities(1.0),
        rain_block_mm=sc.harvest_risk.rain_block_mm,
        grade_factors_bps=sc.hal.grade_factors_bps,
    )
    stats = cvar.day_stats(sset.r, sset.w, sset.survival)
    frontier = cvar.frontier(sset.r, sset.w, alpha=alpha)
    split = cvar.solve(sset.r, sset.w, lam=lam, alpha=alpha)
    first = decision.dates()[0]
    for line in season_lines(
        case.code,
        decision,
        sset,
        stats,
        frontier,
        split,
        [first + timedelta(days=i) for i in range(decision.days)],
    ):
        typer.echo(line)


@plan_app.command("backtest")
def plan_backtest(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="Scenario with harvest_risk and market series"),
    crop: list[str] = typer.Option([], help="Crop code(s); default: all"),
    first_year: int = typer.Option(2018, help="First test marketing year"),
    last_year: int = typer.Option(2025, help="Last test marketing year"),
) -> None:
    """Policies decided as of each season's opening, scored on the real year -> data/plan/backtest.md."""
    from citrus.plan.backtest import report_lines, run_case
    from citrus.simulation.model import grade_probabilities

    sc, archive, cases = _plan_cases(scenario, crop)
    assert sc.harvest_risk is not None
    results = []
    for case in cases:
        for year in range(first_year, last_year + 1):
            r = run_case(
                case,
                archive,
                year,
                base_grades=grade_probabilities(1.0),
                rain_block_mm=sc.harvest_risk.rain_block_mm,
                grade_factors_bps=sc.hal.grade_factors_bps,
            )
            if r is not None:
                results.append(r)
                typer.echo(f"{case.code} {year}: {r.scenarios} senaryo")
    _plan_write("backtest.md", report_lines(results))


@plan_app.command("track")
def plan_track(
    scenario: Path = typer.Option(DEFAULT_DATA_SCENARIO, help="The scenario the chain was simulated from"),
) -> None:
    """Fill "recommendation vs realized" for finalized seasons that have none yet (M6.4)."""
    from datetime import UTC, datetime

    from sqlalchemy import select

    from citrus.db.models import HarvestRecommendation, PriceObservation, Season
    from citrus.db.session import session_scope
    from citrus.plan import track
    from citrus.risk.store import load_archive
    from citrus.simulation import harvest_risk, real
    from citrus.simulation.scenario import SeasonSpecV2, load_scenario_v2, season_schedule

    sc = load_scenario_v2(scenario)
    if sc.harvest_risk is None:
        typer.echo(f"{scenario.name}: no harvest_risk section", err=True)
        raise typer.Exit(1)
    done = 0
    with session_scope() as s:
        archive = None
        for season in s.scalars(select(Season).where(Season.state == "Finalized").order_by(Season.season_id)):
            rec = s.get(HarvestRecommendation, (season.crop_id, season.marketing_year))
            if rec is None or rec.realized is not None or rec.source != "simulate":
                continue
            archive = archive or load_archive(s, sc.weather.location)
            crop = sc.crop(season.crop_id)
            schedule = season_schedule(sc, SeasonSpecV2(crop=crop.id, marketing_year=season.marketing_year))
            prices: dict[tuple[int, int], int] = {}
            real_date = {}
            for day, grade, price, when in s.execute(
                select(
                    PriceObservation.day,
                    PriceObservation.grade,
                    PriceObservation.price_per_gram_wei,
                    PriceObservation.real_date,
                ).where(PriceObservation.crop_id == crop.id)
            ):
                prices[(day, grade)] = int(price)
                if when is not None:
                    real_date[day] = when
            year = real.marketing_year_of(real_date[schedule.window_start_day])
            factor = real.season_weather_of_year(s, sc, year, frost=False)
            risk = harvest_risk.build(archive, sc, crop, schedule, real_date, factor)
            if risk is None:
                continue
            days = list(range(season.window_start_day, season.window_end_day + 1))
            values = track.realized_values(risk.real, track.price_matrix(prices, days))
            rec.realized = [[d, round(float(v), 6)] for d, v in zip(days, values, strict=True)]
            rec.realized_at = datetime.now(UTC)
            done += 1
            typer.echo(f"sezon #{season.season_id} {crop.code} {season.marketing_year}: gerçekleşen yazıldı")
    typer.echo(f"{done} sezon")


@plan_app.command("demo", hidden=True)
def plan_demo(season: int = typer.Option(..., help="Season id (local chain only)")) -> None:
    """E2E: a synthetic, clearly labelled recommendation for a season without real data (31337 only)."""
    from sqlalchemy import delete

    from citrus.db.models import HarvestRecommendation, HarvestRecommendationDay, Season
    from citrus.db.session import session_scope
    from citrus.indexer.service import make_registry
    from citrus.plan.demo import demo_rows

    settings = get_settings()
    if make_registry(settings).deployment.chain_id != 31337:
        typer.echo("plan demo only runs on a local Anvil chain (31337)", err=True)
        raise typer.Exit(1)
    with session_scope() as s:
        row = s.get(Season, season)
        if row is None:
            typer.echo(f"no season {season}; run the indexer first", err=True)
            raise typer.Exit(1)
        rec, days = demo_rows(row.crop_id, row.marketing_year, row.window_start_day, row.window_end_day)
        key = (HarvestRecommendationDay.crop_id == row.crop_id) & (
            HarvestRecommendationDay.marketing_year == row.marketing_year
        )
        s.execute(delete(HarvestRecommendationDay).where(key))
        old = s.get(HarvestRecommendation, (row.crop_id, row.marketing_year))
        if old is not None:
            s.delete(old)
            s.flush()
        s.add(HarvestRecommendation(**rec))
        s.add_all(HarvestRecommendationDay(**d) for d in days)
    typer.echo(f"sezon #{season}: gösterim önerisi yazıldı ({len(days)} gün)")


@plan_app.command("value")
def plan_value() -> None:
    """Tree values (design doc 11.3, ADR-0008) next to the tree market prices -> data/plan/valuation.md."""
    from collections import defaultdict

    from sqlalchemy import select

    from citrus.db.models import Crop, Listing, Trade, Tree, TreeValuation, ValuationBasis
    from citrus.db.session import session_scope
    from citrus.plan import valuation

    with session_scope() as s:
        order = (ValuationBasis.crop_id, ValuationBasis.as_of_day)
        bases = list(s.scalars(select(ValuationBasis).order_by(*order)))
        if not bases:
            typer.echo("no tree valuation: simulate a scenario with a valuation section first", err=True)
            raise typer.Exit(1)
        crop_of = {t.tree_id: t.crop_id for t in s.scalars(select(Tree))}
        code = {c.crop_id: c.code for c in s.scalars(select(Crop))}
        tree_listing = {
            row.listing_id: row for row in s.scalars(select(Listing).where(Listing.asset_type == "Tree"))
        }
        asks: dict[int, list[float]] = defaultdict(list)
        for row in tree_listing.values():
            asks[crop_of[row.token_id]].append(int(row.price_per_unit) / 1e18)
        sales: dict[int, list[float]] = defaultdict(list)
        for t in s.scalars(select(Trade)):
            if t.listing_id in tree_listing:
                sales[crop_of[tree_listing[t.listing_id].token_id]].append(int(t.total_price) / 1e18)
        flows: dict[tuple[int, int], list[list[valuation.Flow]]] = defaultdict(list)
        for row in s.scalars(select(TreeValuation)):
            flows[(row.crop_id, row.as_of_day)].append(valuation.flows_of(row.flows))
        rate = float(bases[0].discount_rate)
        rates = sorted({*valuation.RATES, rate})
        rows = [
            valuation.crop_value(
                code.get(b.crop_id, str(b.crop_id)),
                (b.as_of_day, b.as_of_date, b.marketing_year, float(b.value_per_kg), float(b.tail_per_kg)),
                flows[(b.crop_id, b.as_of_day)],
                rates,
                asks[b.crop_id],
                sales[b.crop_id],
            )
            for b in bases
        ]
        _plan_write("valuation.md", valuation.report_lines(rate, bases[0].max_age, rows))


@plan_app.command("compare")
def plan_compare(
    scenario_name: str = typer.Option("kumluca-100", help="Scenario name in the outcome file names"),
) -> None:
    """Paired naive vs optimizer runs from data/plan/runs/ -> data/plan/compare.md."""
    import json

    from citrus.plan.compare import pairs, report_lines

    runs = get_settings().data_dir / "plan" / "runs"
    outcomes = [
        json.loads(p.read_text(encoding="utf-8")) for p in sorted(runs.glob(f"{scenario_name}-*-*.json"))
    ]
    _plan_write("compare.md", report_lines(scenario_name, pairs(outcomes)))


@plan_app.command("agreements")
def plan_agreements(
    scenario_name: str = typer.Option("kumluca-100", help="Base scenario; -fixed / -hybrid are its pairs"),
    seeds: str = typer.Option("", help="Comma-separated seeds (default: every seed found)"),
) -> None:
    """Producer agreements on the same seeds (M11.5, ADR-0013) -> data/plan/agreements.md.
    Exit 1 if a seed lacks one of the three runs."""
    import json

    from citrus.plan.agreements import compare, report_lines, scenario_names

    runs = get_settings().data_dir / "plan" / "runs"
    outcomes = [
        json.loads(p.read_text(encoding="utf-8"))
        for name in scenario_names(scenario_name).values()
        for p in sorted(runs.glob(f"{name}-naive-*.json"))
    ]
    wanted = [int(s) for s in seeds.split(",") if s.strip()] or None
    results, missing = compare(outcomes, scenario_name, wanted)
    _plan_write("agreements.md", report_lines(scenario_name, results, missing))
    if missing:
        typer.echo("eksik koşular: " + ", ".join(missing), err=True)
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
