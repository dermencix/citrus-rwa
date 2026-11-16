"""Raw chain events and indexer cursors."""

from typing import Any

from sqlalchemy import BigInteger, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from citrus.db.base import Base
from citrus.db.models.offchain import JsonB


class ChainEvent(Base):
    """One decoded log. Projections are always rebuildable from this table."""

    __tablename__ = "chain_events"
    __table_args__ = (
        UniqueConstraint("chain_id", "tx_hash", "log_index", name="uq_chain_events_log"),
        Index("ix_chain_events_order", "chain_id", "block_number", "log_index"),
        # History lookups by argument (`args @> {"treeId": "7"}`, api/history.py).
        Index(
            "ix_chain_events_args", "args", postgresql_using="gin", postgresql_ops={"args": "jsonb_path_ops"}
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    chain_id: Mapped[int] = mapped_column(Integer)
    block_number: Mapped[int] = mapped_column(BigInteger)
    block_hash: Mapped[str] = mapped_column(String(66))
    tx_hash: Mapped[str] = mapped_column(String(66))
    tx_from: Mapped[str] = mapped_column(String(42))
    log_index: Mapped[int] = mapped_column(Integer)
    contract: Mapped[str] = mapped_column(String(40))
    address: Mapped[str] = mapped_column(String(42))
    event_name: Mapped[str] = mapped_column(String(60))
    # uint values are decimal strings, bytes are 0x-hex, structs are objects.
    args: Mapped[dict[str, Any]] = mapped_column(JsonB)


class IndexerState(Base):
    __tablename__ = "indexer_state"

    chain_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    last_ingested_block: Mapped[int | None] = mapped_column(BigInteger)
    last_ingested_hash: Mapped[str | None] = mapped_column(String(66))
    # Hash of the deployment's start block: identifies the chain the projections came from (a reset
    # Anvil reuses chain id and addresses). Cleared when a reorg goes below the start block.
    start_block_hash: Mapped[str | None] = mapped_column(String(66))
    # Projection cursor: last applied (block_number, log_index); -1 means nothing applied yet.
    projected_block: Mapped[int] = mapped_column(BigInteger, default=-1)
    projected_log_index: Mapped[int] = mapped_column(Integer, default=-1)
