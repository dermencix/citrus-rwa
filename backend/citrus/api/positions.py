"""An account's positions (M8.5, ADR-0012) from the raw chain events, like the history views
(`api/history.py`): the events up to the projection's cursor, each with the sim day it happened on
(the last `SimClock.DayAdvanced` before it). The bookkeeping itself is `exchange/positions.py`.

Read: the ERC-1155 transfers that moved the account's lots, the market events of the same
transactions (`Claimed`, `Settled`, `Purchased`, `HalPurchase`) and the Hal's product settings
(`ProductConfigured`, `ReferenceSynced`) for the cost of claims.
"""

from bisect import bisect_left

from sqlalchemy import or_, select, tuple_, type_coerce
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, IndexerState
from citrus.exchange.positions import Event, HalHistory

TRANSFERS = ("TransferSingle", "TransferBatch")
MARKET = ("Claimed", "Settled", "Purchased", "HalPurchase")
HAL_SETTINGS = ("ProductConfigured", "ReferenceSynced")


def _cut(s: Session, chain_id: int) -> tuple[int, int] | None:
    state = s.get(IndexerState, chain_id)
    if state is None or state.projected_block < 0:
        return None
    return state.projected_block, state.projected_log_index


class _Days:
    """Sim day of a point of the chain: the last DayAdvanced before it."""

    def __init__(self, s: Session, chain_id: int, cut: tuple[int, int]) -> None:
        rows = s.execute(
            select(ChainEvent.block_number, ChainEvent.log_index, ChainEvent.args)
            .where(
                ChainEvent.chain_id == chain_id,
                ChainEvent.contract == "SimClock",
                ChainEvent.event_name == "DayAdvanced",
                tuple_(ChainEvent.block_number, ChainEvent.log_index) <= cut,
            )
            .order_by(ChainEvent.block_number, ChainEvent.log_index)
        ).all()
        self.points = [(int(b), int(i)) for b, i, _ in rows]
        self.days = [int(a["newDay"]) for _, _, a in rows]

    def at(self, block: int, log_index: int) -> int:
        i = bisect_left(self.points, (block, log_index))
        return self.days[i - 1] if i > 0 else 0


def _event(e: ChainEvent, days: _Days) -> Event:
    return Event(
        e.block_number, e.log_index, e.tx_hash, e.event_name, e.args, days.at(e.block_number, e.log_index)
    )


def account_events(s: Session, chain_id: int, account: str) -> list[Event]:
    """The account's lot transfers and the market events beside them, in chain order."""
    cut = _cut(s, chain_id)
    if cut is None:
        return []
    args = type_coerce(ChainEvent.args, JSONB)
    in_range = (ChainEvent.chain_id == chain_id, tuple_(ChainEvent.block_number, ChainEvent.log_index) <= cut)
    transfers = list(
        s.scalars(
            select(ChainEvent).where(
                *in_range,
                ChainEvent.contract == "CitrusHarvestToken",
                ChainEvent.event_name.in_(TRANSFERS),
                or_(args["from"].astext == account, args["to"].astext == account),
            )
        )
    )
    txs = {e.tx_hash for e in transfers}
    market = (
        list(
            s.scalars(
                select(ChainEvent).where(
                    *in_range, ChainEvent.tx_hash.in_(txs), ChainEvent.event_name.in_(MARKET)
                )
            )
        )
        if txs
        else []
    )
    days = _Days(s, chain_id, cut)
    return sorted((_event(e, days) for e in transfers + market), key=lambda x: x.seq)


def hal_history(s: Session, chain_id: int) -> HalHistory:
    cut = _cut(s, chain_id)
    if cut is None:
        return HalHistory([])
    rows = s.scalars(
        select(ChainEvent).where(
            ChainEvent.chain_id == chain_id,
            tuple_(ChainEvent.block_number, ChainEvent.log_index) <= cut,
            ChainEvent.contract == "HalBuyer",
            ChainEvent.event_name.in_(HAL_SETTINGS),
        )
    )
    # Days do not matter for the settings: only their order.
    return HalHistory(Event(e.block_number, e.log_index, e.tx_hash, e.event_name, e.args, 0) for e in rows)
