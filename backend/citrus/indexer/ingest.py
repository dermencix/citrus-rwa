"""Stage 1: copy contract logs into chain_events, idempotently, and detect reorgs."""

from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from web3.exceptions import BlockNotFound

from citrus.chain.registry import Registry, hex0x
from citrus.db.models import ChainEvent, IndexerState


@dataclass
class IngestResult:
    from_block: int | None = None
    to_block: int | None = None
    inserted: int = 0
    reorg_ancestor: int | None = None  # set when a reorg was rolled back to this block

    @property
    def reorged(self) -> bool:
        return self.reorg_ancestor is not None


def get_state(s: Session, chain_id: int) -> IndexerState:
    state = s.get(IndexerState, chain_id)
    if state is None:
        state = IndexerState(chain_id=chain_id, projected_block=-1, projected_log_index=-1)
        s.add(state)
        s.flush()
    return state


def _chain_hash(registry: Registry, block_number: int) -> str | None:
    try:
        block_hash = registry.w3.eth.get_block(block_number).get("hash")
    except BlockNotFound:
        return None
    return hex0x(block_hash) if block_hash is not None else None


def find_reorg_ancestor(s: Session, registry: Registry, state: IndexerState) -> int | None:
    """Returns the last block still on the canonical chain if our ingested tip was reorged out."""
    if state.last_ingested_block is None:
        return None
    if _chain_hash(registry, state.last_ingested_block) == state.last_ingested_hash:
        return None
    stored = s.execute(
        select(ChainEvent.block_number, ChainEvent.block_hash)
        .where(ChainEvent.chain_id == state.chain_id)
        .distinct()
        .order_by(ChainEvent.block_number.desc())
    )
    for block_number, block_hash in stored:
        if _chain_hash(registry, block_number) == block_hash:
            return block_number
    return registry.deployment.start_block - 1


def rollback_to(s: Session, registry: Registry, state: IndexerState, ancestor: int) -> None:
    s.execute(
        delete(ChainEvent).where(ChainEvent.chain_id == state.chain_id, ChainEvent.block_number > ancestor)
    )
    if ancestor < registry.deployment.start_block:
        state.last_ingested_block = None
        state.last_ingested_hash = None
    else:
        state.last_ingested_block = ancestor
        state.last_ingested_hash = _chain_hash(registry, ancestor)


def ingest(
    s: Session, registry: Registry, *, confirmations: int = 0, chunk_size: int = 2_000
) -> IngestResult:
    chain_id = registry.deployment.chain_id
    state = get_state(s, chain_id)
    result = IngestResult()

    ancestor = find_reorg_ancestor(s, registry, state)
    if ancestor is not None:
        rollback_to(s, registry, state, ancestor)
        result.reorg_ancestor = ancestor

    w3 = registry.w3
    target = w3.eth.block_number - confirmations
    start = (
        state.last_ingested_block + 1
        if state.last_ingested_block is not None
        else registry.deployment.start_block
    )
    if target < start:
        return result

    result.from_block, result.to_block = start, target
    tx_from: dict[str, str] = {}
    for lo in range(start, target + 1, chunk_size):
        hi = min(lo + chunk_size - 1, target)
        logs = w3.eth.get_logs({"fromBlock": lo, "toBlock": hi, "address": registry.addresses})  # type: ignore[typeddict-item]
        rows = []
        for log in logs:
            decoded = registry.decode(log)
            if decoded is None:
                continue
            if decoded.tx_hash not in tx_from:
                tx_from[decoded.tx_hash] = str(w3.eth.get_transaction(decoded.tx_hash)["from"]).lower()  # type: ignore[arg-type]
            rows.append(
                {
                    "chain_id": chain_id,
                    "block_number": decoded.block_number,
                    "block_hash": decoded.block_hash,
                    "tx_hash": decoded.tx_hash,
                    "tx_from": tx_from[decoded.tx_hash],
                    "log_index": decoded.log_index,
                    "contract": decoded.contract,
                    "address": decoded.address,
                    "event_name": decoded.event_name,
                    "args": decoded.args,
                }
            )
        if rows:
            # RETURNING counts only new rows; rowcount is unreliable for multi-row inserts.
            stmt = (
                insert(ChainEvent)
                .values(rows)
                .on_conflict_do_nothing(constraint="uq_chain_events_log")
                .returning(ChainEvent.id)
            )
            result.inserted += len(s.execute(stmt).all())

    state.last_ingested_block = target
    state.last_ingested_hash = _chain_hash(registry, target)
    return result
