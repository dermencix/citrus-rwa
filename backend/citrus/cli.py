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
