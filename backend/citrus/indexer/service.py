"""Indexer entry points used by the CLI and tests."""

import time
from dataclasses import dataclass

from sqlalchemy import Engine

from citrus.chain.registry import Deployment, Registry, make_web3
from citrus.config import Settings
from citrus.db.session import session_scope
from citrus.indexer.ingest import IngestResult, ingest
from citrus.indexer.projector import project, reset_projections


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


def follow(engine: Engine, registry: Registry, settings: Settings) -> None:
    while True:
        index_once(engine, registry, settings)
        time.sleep(settings.poll_interval_seconds)
