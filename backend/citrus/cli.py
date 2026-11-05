"""`citrus` command line: database, seed, indexer and API."""

from pathlib import Path

import typer
from alembic import command
from alembic.config import Config

from citrus.config import BACKEND_ROOT, get_settings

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


if __name__ == "__main__":
    app()
