"""`citrus stack-check`: the M2 definition of done on a throwaway stack, in one command.

A temporary database on the development Postgres server and a fresh Anvil on a free port, so the
development stack (8545, `citrus`) and the test databases are never touched. On that stack:

1. migrations from an empty schema, then a model/migration drift check (`alembic check`);
2. DeployLocal + the M1 lifecycle (PlayLifecycle) + a few spot exchange events (PlaySpotFill);
3. startup checks (deployment, node, ABIs vs `contracts/out` and handlers);
4. index; index again (nothing new, projections unchanged);
5. verify at the indexed block and the money supply / stock reports;
6. rebuild from the stored events: identical projections, verify again.

Everything it started is stopped and the database dropped at the end, also on failure or Ctrl+C
(`keep_db` keeps the database for inspection). The first failing step stops the run.
"""

import io
import time
import uuid
import warnings
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, create_engine, inspect, make_url, select, text

from citrus.config import BACKEND_ROOT, Settings
from citrus.db.models import PROJECTION_TABLES
from citrus.db.session import session_scope


@dataclass
class Step:
    name: str
    ok: bool
    seconds: float
    detail: str = ""

    def line(self) -> str:
        return f"{'ok  ' if self.ok else 'FAIL'} {self.name:<24} {self.seconds:6.1f}s  {self.detail}".rstrip()


class StepFailed(Exception):
    pass


def projection_snapshot(engine: Engine) -> dict[str, list[tuple[Any, ...]]]:
    """Every projection row, sorted, for equality checks."""
    snapshot = {}
    with session_scope(engine) as s:
        for model in PROJECTION_TABLES:
            columns = [c.key for c in inspect(model).columns]
            rows = s.execute(select(*[getattr(model, c) for c in columns])).all()
            snapshot[model.__tablename__] = sorted(tuple(r) for r in rows)
    return snapshot


def _changed_tables(before: dict[str, list[Any]], after: dict[str, list[Any]]) -> str:
    changed = [name for name in before if before[name] != after.get(name)]
    return "projections changed: " + ", ".join(changed)


@contextmanager
def temporary_database(server_url: str, *, keep: bool, log: Callable[[str], None]) -> Iterator[str]:
    """A new, uniquely named database on the server of `server_url`; dropped on exit unless `keep`."""
    url = make_url(server_url)
    name = f"citrus_check_{uuid.uuid4().hex[:10]}"
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
        target = url.set(database=name).render_as_string(hide_password=False)
        try:
            yield target
        finally:
            if keep:
                log(f"kept database {name} ({url.set(database=name).render_as_string()})")
            else:
                with admin.connect() as conn:
                    conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


def run_stack_check(
    settings: Settings, *, keep_db: bool = False, log: Callable[[str], None] = print
) -> list[Step]:
    from alembic import command
    from alembic.config import Config

    from citrus.cli import alembic_upgrade
    from citrus.devtools.anvil import LocalChain, foundry_bin, free_port, local_chain
    from citrus.domain import reports
    from citrus.indexer.checks import startup_problems
    from citrus.indexer.service import index_once, rebuild
    from citrus.indexer.verify import format_text, verify_report

    steps: list[Step] = []

    def step(name: str, fn: Callable[[], str | None]) -> None:
        started = time.monotonic()
        try:
            detail, ok = fn() or "", True
        except Exception as exc:  # reported as the failing step, then the run stops
            detail, ok = f"{exc.__class__.__name__}: {exc}", False
        steps.append(Step(name, ok, time.monotonic() - started, detail))
        log(steps[-1].line())
        if not ok:
            raise StepFailed(name)

    def require(condition: bool, message: str) -> None:
        if not condition:
            raise AssertionError(message)

    stack = ExitStack()
    started = time.monotonic()
    with stack:
        try:

            def foundry() -> str:
                missing = [n for n in ("anvil", "forge") if foundry_bin(n) is None]
                require(not missing, f"not found: {', '.join(missing)} (PATH or ~/.foundry/bin)")
                return ""

            step("foundry", foundry)

            database: dict[str, Any] = {}

            def create_db() -> str:
                url = stack.enter_context(temporary_database(settings.database_url, keep=keep_db, log=log))
                engine = create_engine(url)
                stack.callback(engine.dispose)
                database.update(url=url, engine=engine)
                return make_url(url).database or ""

            step("temporary database", create_db)
            url: str = database["url"]
            engine: Engine = database["engine"]

            def migrate() -> str:
                with warnings.catch_warnings():
                    # Alembic's PostgreSQL dialect warns about autoincrement in old migrations.
                    warnings.simplefilter("ignore", UserWarning)
                    alembic_upgrade(url)
                    cfg = Config(str(BACKEND_ROOT / "alembic.ini"), stdout=io.StringIO())
                    cfg.set_main_option("sqlalchemy.url", url)
                    command.check(cfg)  # raises if the models and the migrations disagree
                return "head, no model drift"

            step("migrations", migrate)

            chain: dict[str, LocalChain] = {}

            def deploy() -> str:
                port = free_port()
                lc = stack.enter_context(local_chain(port, settings.model_copy(update={"database_url": url})))
                chain["lc"] = lc
                return f"anvil :{port}, DeployLocal"

            step("chain + deploy", deploy)
            lc = chain["lc"]
            registry, check_settings = lc.registry, lc.settings

            step("M1 lifecycle", lambda: lc.forge_script("script/PlayLifecycle.s.sol") or "PlayLifecycle")
            step("spot fills", lambda: lc.forge_script("script/PlaySpotFill.s.sol") or "PlaySpotFill")

            def startup() -> str:
                problems = startup_problems(registry, check_settings)
                fatal = [p.message for p in problems if p.fatal]
                require(not fatal, "; ".join(fatal))
                return f"{len(problems)} warning(s)" if problems else ""

            step("startup checks", startup)

            def index() -> str:
                run = index_once(engine, registry, check_settings)
                require(run.ingest.inserted > 0, "no events ingested")
                require(
                    run.projected == run.ingest.inserted, f"{run.projected}/{run.ingest.inserted} projected"
                )
                return f"{run.ingest.inserted} events, blocks {run.ingest.from_block}..{run.ingest.to_block}"

            step("index", index)
            snapshot: dict[str, Any] = {"before": projection_snapshot(engine)}

            def reindex() -> str:
                run = index_once(engine, registry, check_settings)
                require(run.ingest.inserted == 0 and run.projected == 0, "new events on an idle chain")
                after = projection_snapshot(engine)
                require(after == snapshot["before"], _changed_tables(snapshot["before"], after))
                return "nothing new, projections unchanged"

            step("index again", reindex)

            def verify_chain() -> str:
                with session_scope(engine) as s:
                    report = verify_report(s, registry)
                if report.status != "match":
                    lines = format_text(report)
                    raise AssertionError("\n".join(lines[1:21] + (["..."] if len(lines) > 21 else [])))
                return f"{report.checked} checks at block {report.block}"

            step("verify", verify_chain)

            def consistency() -> str:
                hal = registry.deployment.addresses.get("HalBuyer", "").lower() or None
                with session_scope(engine) as s:
                    checks = [*reports.money_supply(s, hal).checks, *reports.stock(s).checks]
                failed = [f"{c.name}: {c.detail}" for c in checks if not c.ok]
                require(not failed, "; ".join(failed))
                return f"{len(checks)} supply/stock checks"

            step("reports", consistency)

            def rebuild_all() -> str:
                replayed = rebuild(engine, registry)
                after = projection_snapshot(engine)
                require(after == snapshot["before"], _changed_tables(snapshot["before"], after))
                rows = sum(len(v) for v in after.values())
                return f"{replayed} events replayed, {rows} rows identical"

            step("rebuild", rebuild_all)
            step("verify after rebuild", verify_chain)
        except StepFailed:
            pass
        started = time.monotonic()
    # The stack closed: Anvil stopped, deployments file removed, engine disposed, database dropped.
    steps.append(Step("cleanup", True, time.monotonic() - started, "anvil stopped, database dropped"))
    log(steps[-1].line())
    return steps
