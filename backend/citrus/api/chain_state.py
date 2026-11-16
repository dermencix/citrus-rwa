"""Which chain state an API response reflects.

Every response that reads the database carries the indexer position of the same snapshot the
endpoint reads (REPEATABLE READ, `deps.begin_snapshot`), as headers:

- `X-Citrus-As-Of-Block` / `X-Citrus-As-Of-Block-Hash`: read models include every event up to and
  including this block. Absent while nothing is indexed.
- `X-Citrus-Sync-Status`: `synced` (every ingested event is projected), `projecting` (newer events
  are stored but not applied yet) or `empty` (nothing indexed for this chain).
- `X-Citrus-Deployment`: `<chain id>:<hash of the deployment's start block>`. A chain reset (a new
  Anvil, a redeploy) changes it, so a client never mixes results of two chains.

The node's head is not consulted here (no RPC per request); compare `as_of_block` with a receipt's
block to tell "not mined" from "mined, indexer not caught up yet". `/indexer/status` adds the head.
"""

from dataclasses import dataclass
from typing import Literal

from fastapi import Response
from sqlalchemy import exists, select, tuple_
from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, IndexerState

SyncStatus = Literal["synced", "projecting", "empty"]

AS_OF_BLOCK = "X-Citrus-As-Of-Block"
AS_OF_BLOCK_HASH = "X-Citrus-As-Of-Block-Hash"
SYNC_STATUS = "X-Citrus-Sync-Status"
DEPLOYMENT = "X-Citrus-Deployment"
HEADERS = [AS_OF_BLOCK, AS_OF_BLOCK_HASH, SYNC_STATUS, DEPLOYMENT]


@dataclass(frozen=True)
class ChainState:
    as_of_block: int | None
    as_of_block_hash: str | None
    sync_status: SyncStatus
    deployment_id: str | None

    def apply(self, response: Response) -> None:
        response.headers[SYNC_STATUS] = self.sync_status
        if self.as_of_block is not None:
            response.headers[AS_OF_BLOCK] = str(self.as_of_block)
        if self.as_of_block_hash is not None:
            response.headers[AS_OF_BLOCK_HASH] = self.as_of_block_hash
        if self.deployment_id is not None:
            response.headers[DEPLOYMENT] = self.deployment_id


EMPTY = ChainState(None, None, "empty", None)


def read_chain_state(s: Session, chain_id: int) -> ChainState:
    """One statement, so it is cheap enough for every request."""
    state = IndexerState.__table__.c
    events = ChainEvent.__table__.c
    pending = exists().where(
        events.chain_id == chain_id,
        tuple_(events.block_number, events.log_index)
        > tuple_(state.projected_block, state.projected_log_index),
    )
    projected_hash = (
        select(events.block_hash)
        .where(events.chain_id == chain_id, events.block_number == state.projected_block)
        .limit(1)
        .scalar_subquery()
    )
    row = s.execute(
        select(
            state.last_ingested_block,
            state.last_ingested_hash,
            state.projected_block,
            state.start_block_hash,
            pending.label("pending"),
            projected_hash.label("projected_hash"),
        ).where(state.chain_id == chain_id)
    ).first()
    if row is None or row.last_ingested_block is None:
        return EMPTY
    deployment = f"{chain_id}:{row.start_block_hash}" if row.start_block_hash else None
    if not row.pending:
        return ChainState(row.last_ingested_block, row.last_ingested_hash, "synced", deployment)
    # The projector applies a run to its end in one transaction, so the block of the last applied
    # event is complete in every snapshot.
    if row.projected_block < 0:
        return ChainState(None, None, "projecting", deployment)
    return ChainState(row.projected_block, row.projected_hash, "projecting", deployment)
