"""Indexer entry points used by the CLI and tests."""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from requests.exceptions import RequestException
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from citrus.chain.registry import Deployment, Registry, make_web3
from citrus.config import Settings
from citrus.db.session import session_scope
from citrus.indexer.ingest import ChainChangedDuringIngest, IngestResult, ingest
from citrus.indexer.projector import project, reset_projections
from citrus.metadata.store import publish_lots

log = logging.getLogger("citrus.indexer")


@dataclass
class IndexRun:
    ingest: IngestResult
    projected: int


def make_registry(settings: Settings) -> Registry:
    return Registry(make_web3(settings.rpc_url), Deployment.from_file(settings.deployments_file))


# pg_advisory_lock key space: one lock per chain, shared by every indexer process on the database.
LOCK_NAMESPACE = 0x43_49_54_52  # "CITR"


@contextmanager
def indexer_lock(engine: Engine, chain_id: int) -> Iterator[None]:
    """Serializes ingest, reorg handling and projection (and rebuilds) of one chain across processes:
    an `index --follow` and a one-off `index` or `index-rebuild` take turns instead of applying the
    same events twice. A PostgreSQL session-level advisory lock, held on its own connection for the
    whole run (it spans several transactions) and released explicitly; it also goes away if the
    process dies, because the connection closes. Other databases (none used today) are not locked."""
    if engine.dialect.name != "postgresql":
        yield
        return
    key = {"ns": LOCK_NAMESPACE, "key": chain_id}
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:ns, :key)"), key)
        conn.commit()
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:ns, :key)"), key)
            conn.commit()


def index_once(engine: Engine, registry: Registry, settings: Settings) -> IndexRun:
    chain_id = registry.deployment.chain_id
    with indexer_lock(engine, chain_id):
        run = _index_once(engine, registry, settings, chain_id)
        if run.projected:
            # Lots come from the chain, so their metadata documents are published here. Not part of
            # the projection: its own transaction, and rebuilds never touch it (ADR-0001).
            with session_scope(engine) as s:
                publish_lots(s, settings.public_base_url)
        return run


def _index_once(engine: Engine, registry: Registry, settings: Settings, chain_id: int) -> IndexRun:
    """One round. Normally two transactions: new raw events are kept even if a handler fails, and
    projection then catches up. After a reorg the raw rollback, the projection reset, the replay and
    both cursors move in ONE transaction: readers never see empty projections, and if the replay
    fails everything rolls back, the stored tip hash stays stale and the next round finds the reorg
    again (no "rebuild pending" state to forget)."""
    with session_scope(engine) as s:
        result = ingest(s, registry, confirmations=settings.confirmations, chunk_size=settings.log_chunk_size)
        if result.reorged:
            # Projections are not reversible; rebuild them from the surviving raw events.
            reset_projections(s, chain_id)
            return IndexRun(ingest=result, projected=project(s, chain_id))
    with session_scope(engine) as s:
        projected = project(s, chain_id)
    return IndexRun(ingest=result, projected=projected)


def rebuild(engine: Engine, registry: Registry) -> int:
    chain_id = registry.deployment.chain_id
    with indexer_lock(engine, chain_id), session_scope(engine) as s:
        reset_projections(s, chain_id)
        return project(s, chain_id)


# Node or database temporarily unreachable (e.g. Anvil restarted). Anything else is a bug and
# should crash loudly instead of being retried forever.
TRANSIENT_ERRORS: tuple[type[BaseException], ...] = (
    RequestException,
    OperationalError,
    OSError,
    ChainChangedDuringIngest,
)
MAX_BACKOFF_SECONDS = 30.0


def follow(
    engine: Engine,
    registry: Registry,
    settings: Settings,
    *,
    index: Callable[[Engine, Registry, Settings], IndexRun] = index_once,
    sleep: Callable[[float], None] = time.sleep,
    max_rounds: int | None = None,
) -> None:
    """Polls for new blocks. Survives node/database outages with exponential backoff."""
    delay = settings.poll_interval_seconds
    rounds = 0
    while max_rounds is None or rounds < max_rounds:
        rounds += 1
        try:
            index(engine, registry, settings)
        except TRANSIENT_ERRORS as exc:
            log.warning("indexer: %s; retrying in %.0f s", exc.__class__.__name__, delay)
            sleep(delay)
            delay = min(delay * 2, MAX_BACKOFF_SECONDS)
            continue
        if delay != settings.poll_interval_seconds:
            log.info("indexer: connection restored")
        delay = settings.poll_interval_seconds
        sleep(delay)
