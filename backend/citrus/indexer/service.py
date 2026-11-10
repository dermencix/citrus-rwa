"""Indexer entry points used by the CLI and tests."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from requests.exceptions import RequestException
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError

from citrus.chain.registry import Deployment, Registry, make_web3
from citrus.config import Settings
from citrus.db.session import session_scope
from citrus.indexer.ingest import ChainChangedDuringIngest, IngestResult, ingest
from citrus.indexer.projector import project, reset_projections

log = logging.getLogger("citrus.indexer")


@dataclass
class IndexRun:
    ingest: IngestResult
    projected: int


def make_registry(settings: Settings) -> Registry:
    return Registry(make_web3(settings.rpc_url), Deployment.from_file(settings.deployments_file))


def index_once(engine: Engine, registry: Registry, settings: Settings) -> IndexRun:
    chain_id = registry.deployment.chain_id
    with session_scope(engine) as s:
        result = ingest(s, registry, confirmations=settings.confirmations, chunk_size=settings.log_chunk_size)
        if result.reorged:
            # Projections are not reversible; rebuild them from the surviving raw events.
            reset_projections(s, chain_id)
    with session_scope(engine) as s:
        projected = project(s, chain_id)
    return IndexRun(ingest=result, projected=projected)


def rebuild(engine: Engine, registry: Registry) -> int:
    chain_id = registry.deployment.chain_id
    with session_scope(engine) as s:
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
