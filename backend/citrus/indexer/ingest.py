"""Stage 1: copy contract logs into chain_events, idempotently, and detect reorgs.

Reorgs between rounds are found by comparing the stored tip hash with the chain. A reorg during a
round is caught too: the target block's hash is pinned before the scan and checked again after it,
together with the hash of every block the logs came from. If anything moved, the round's inserts are
rolled back (savepoint) and the scan is retried, so events of an orphaned block are never stored
next to a tip hash of the new chain."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from web3.exceptions import BlockNotFound, TransactionNotFound

from citrus.chain.registry import Registry, hex0x, raw_int, rpc, rpc_batch
from citrus.db.models import ChainEvent, IndexerState

MAX_SCAN_ATTEMPTS = 3


class ChainChangedDuringIngest(RuntimeError):
    """The chain kept changing while blocks were scanned; nothing was stored. Retry later."""


class UnknownEvent(RuntimeError):
    """A log of one of our contracts that the ABIs cannot decode; nothing of the scan is stored."""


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
    """The chain's indexer row, locked until the transaction ends (SELECT ... FOR UPDATE): a second
    writer that bypasses `indexer_lock` still waits here and then reads the moved cursor."""
    state = s.get(IndexerState, chain_id, with_for_update=True)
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


def _chain_hashes(registry: Registry, block_numbers: list[int]) -> dict[int, str | None]:
    """The canonical hash of each block (None if it no longer exists), fetched in batches."""
    blocks = rpc_batch(registry.w3, "eth_getBlockByNumber", [[hex(n), False] for n in block_numbers])
    return {
        n: hex0x(b["hash"]) if b and b.get("hash") is not None else None
        for n, b in zip(block_numbers, blocks, strict=True)
    }


def _get_logs(registry: Registry, lo: int, hi: int) -> list[dict[str, Any]]:
    """Raw logs of our contracts in blocks lo..hi (hex strings; `Registry.decode` reads them)."""
    return rpc(
        registry.w3,
        "eth_getLogs",
        [{"fromBlock": hex(lo), "toBlock": hex(hi), "address": registry.addresses}],
    )


def _senders(registry: Registry, tx_hashes: list[str]) -> list[str]:
    """Each transaction's sender, lowercase. A transaction the node no longer knows was in a block
    that has been replaced: TransactionNotFound, and the scan is retried."""
    txs = rpc_batch(registry.w3, "eth_getTransactionByHash", [[h] for h in tx_hashes])
    for h, tx in zip(tx_hashes, txs, strict=True):
        if tx is None:
            raise TransactionNotFound(f"transaction {h} is no longer known")
    return [tx["from"].lower() for tx in txs]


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
        state.start_block_hash = None  # another chain or deployment: a new identity
    else:
        state.last_ingested_block = ancestor
        state.last_ingested_hash = _chain_hash(registry, ancestor)


def _remember_start(registry: Registry, state: IndexerState) -> None:
    """Records the start block's hash once blocks from it are ingested (deployment identity for the
    API); also fills it in for a database indexed before the column existed."""
    if state.start_block_hash is None and state.last_ingested_block is not None:
        state.start_block_hash = _chain_hash(registry, registry.deployment.start_block)


def ingest(
    s: Session, registry: Registry, *, confirmations: int = 0, chunk_size: int = 2_000
) -> IngestResult:
    chain_id = registry.deployment.chain_id
    state = get_state(s, chain_id)
    result = IngestResult()
    w3 = registry.w3

    for _ in range(MAX_SCAN_ATTEMPTS):
        # Each attempt starts from the stored tip: a reorg during the previous attempt may also have
        # replaced blocks ingested in earlier rounds.
        ancestor = find_reorg_ancestor(s, registry, state)
        if ancestor is not None:
            rollback_to(s, registry, state, ancestor)
            previous = result.reorg_ancestor
            result.reorg_ancestor = ancestor if previous is None else min(previous, ancestor)

        _remember_start(registry, state)
        target = w3.eth.block_number - confirmations
        start = (
            state.last_ingested_block + 1
            if state.last_ingested_block is not None
            else registry.deployment.start_block
        )
        if target < start:
            return result
        result.from_block, result.to_block = start, target

        tip = (state.last_ingested_block, state.last_ingested_hash)
        target_hash = _chain_hash(registry, target)
        savepoint = s.begin_nested()
        try:
            inserted, log_blocks = _scan(s, registry, chain_id, start, target, chunk_size)
        except TransactionNotFound:  # a scanned transaction vanished: its block was replaced
            savepoint.rollback()
            continue
        unchanged = (
            target_hash is not None
            and _chain_hash(registry, target) == target_hash
            and (tip[0] is None or _chain_hash(registry, tip[0]) == tip[1])
            and _chain_hashes(registry, list(log_blocks)) == log_blocks
        )
        if unchanged:
            savepoint.commit()
            result.inserted += inserted
            state.last_ingested_block = target
            state.last_ingested_hash = target_hash
            _remember_start(registry, state)
            return result
        savepoint.rollback()  # logs and chain disagree: drop this scan and read the chain again
    raise ChainChangedDuringIngest(f"the chain kept changing during {MAX_SCAN_ATTEMPTS} scans")


def _scan(
    s: Session, registry: Registry, chain_id: int, start: int, target: int, chunk_size: int
) -> tuple[int, dict[int, str]]:
    """Inserts the logs of blocks start..target; returns the new rows and each log block's hash."""
    inserted = 0
    log_blocks: dict[int, str] = {}
    tx_from: dict[str, str] = {}
    for lo in range(start, target + 1, chunk_size):
        hi = min(lo + chunk_size - 1, target)
        decoded_logs = []
        for log in _get_logs(registry, lo, hi):
            decoded = registry.decode(log)
            if decoded is None:
                # Only our contracts' logs are requested, so this is an event missing from the ABI
                # (stale `citrus sync-abis`, or a deployment that doesn't match the ABIs). Skipping
                # it would lose it for good once the cursor moves on.
                raise UnknownEvent(
                    f"unknown event from {log['address']} at block {raw_int(log['blockNumber'])} "
                    f"(topic {hex0x(log['topics'][0]) if log['topics'] else 'none'}); "
                    "run `forge build` and `citrus sync-abis`, or check the deployments file"
                )
            log_blocks[decoded.block_number] = decoded.block_hash
            decoded_logs.append(decoded)
        # Senders are not in the logs: look up every new transaction of the chunk in batches.
        new_txs = list(dict.fromkeys(d.tx_hash for d in decoded_logs if d.tx_hash not in tx_from))
        tx_from.update(zip(new_txs, _senders(registry, new_txs), strict=True))
        rows = []
        for decoded in decoded_logs:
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
            inserted += len(s.execute(stmt).all())
    return inserted, log_blocks
