"""Event history of a tree or a lot, read from the raw `chain_events` (no new event infrastructure).

Which events belong to an object:

- Tree: its mint and transfers (`CitrusTreeNFT`), season beneficiary, harvest day choices and
  producer overrides, its harvest reports and their approval/rejection (`CitrusSeasonManager`),
  and every event of its marketplace listings.
- Lot: its creation and ERC-1155 transfers (`CitrusHarvestToken`), the approved reports that fed it
  and their submissions, claims, Hal purchases, its settled spot exchange fills (M7.2; failed fills
  change nothing and are left out), and every event of its marketplace listings.

Reports and listings are found through the projections (same snapshot), their events in the raw
table. Only events the projections already include are returned (up to the projection cursor), so
a history never runs ahead of the rest of the response's chain state (`chain_state.py`). Each
entry carries the simulation day it happened on: the last `SimClock.DayAdvanced` before it.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, and_, false, func, literal, not_, or_, select, tuple_, type_coerce
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, aliased

from citrus.api import schemas
from citrus.db.models import ChainEvent, HarvestReport, IndexerState, Listing

# The column type is portable JSON; on PostgreSQL it is JSONB, whose operators these queries use.
ARGS = type_coerce(ChainEvent.args, JSONB)
ZERO_ADDRESS = "0x" + "00" * 20
TREE_ASSET, LOT_ASSET = "Tree", "Harvest"  # Listing.asset_type (indexer `market.ASSET_TYPES`)


def _event(contract: str, *names: str) -> ColumnElement[bool]:
    return and_(ChainEvent.contract == contract, ChainEvent.event_name.in_(names))


def _has(**args: object) -> ColumnElement[bool]:
    """JSONB containment, served by the GIN index on `chain_events.args`."""
    return ARGS.contains(args)


def _any_of(key: str, ids: Sequence[int]) -> ColumnElement[bool]:
    return or_(*(_has(**{key: str(i)}) for i in ids)) if ids else false()


def _listing_ids(s: Session, asset_type: str, token_id: int) -> list[int]:
    return list(
        s.scalars(
            select(Listing.listing_id).where(Listing.asset_type == asset_type, Listing.token_id == token_id)
        )
    )


def tree_filter(s: Session, tree_id: int) -> ColumnElement[bool]:
    reports = list(s.scalars(select(HarvestReport.report_id).where(HarvestReport.tree_id == tree_id)))
    tid = str(tree_id)
    return or_(
        and_(_event("CitrusTreeNFT", "TreeMinted"), _has(treeId=tid)),
        # The mint's Transfer from address zero repeats TreeMinted.
        and_(_event("CitrusTreeNFT", "Transfer"), _has(tokenId=tid), not_(_has(**{"from": ZERO_ADDRESS}))),
        and_(
            _event(
                "CitrusSeasonManager",
                "BeneficiaryRecorded",
                "HarvestDayChosen",
                "HarvestDaySetByProducer",
                "ReportSubmitted",
                "ServiceFeePaid",
                "ShareForfeited",
            ),
            _has(treeId=tid),
        ),
        and_(_event("CitrusSeasonManager", "ReportApproved", "ReportRejected"), _any_of("reportId", reports)),
        and_(
            ChainEvent.contract == "CitrusMarketplace",
            _any_of("listingId", _listing_ids(s, TREE_ASSET, tree_id)),
        ),
    )


def lot_filter(s: Session, lot_id: int) -> ColumnElement[bool]:
    reports = list(s.scalars(select(HarvestReport.report_id).where(HarvestReport.lot_id == lot_id)))
    lid = str(lot_id)
    return or_(
        and_(_event("CitrusHarvestToken", "LotCreated"), _has(lotId=lid)),
        and_(_event("CitrusHarvestToken", "TransferSingle"), _has(id=lid)),
        and_(_event("CitrusHarvestToken", "TransferBatch"), _has(ids=[lid])),
        and_(_event("CitrusSeasonManager", "ReportApproved", "Claimed"), _has(lotId=lid)),
        and_(_event("CitrusSeasonManager", "ReportSubmitted"), _any_of("reportId", reports)),
        and_(_event("HalBuyer", "HalPurchase"), _has(lotId=lid)),
        and_(_event("CitrusSpotSettlement", "Settled"), _has(lotId=lid)),
        and_(
            ChainEvent.contract == "CitrusMarketplace",
            _any_of("listingId", _listing_ids(s, LOT_ASSET, lot_id)),
        ),
    )


def _int(value: Any) -> int | None:
    return int(value) if isinstance(value, str) and value.isdigit() else None


def links(contract: str, event: str, args: dict[str, Any]) -> schemas.HistoryLinksOut:
    """Objects an event points to, so a timeline can link them."""
    tree = _int(args.get("treeId"))
    lot = _int(args.get("lotId"))
    if contract == "CitrusTreeNFT" and tree is None:
        tree = _int(args.get("tokenId"))
    if contract == "CitrusHarvestToken" and lot is None:
        lot = _int(args.get("id"))
    if contract == "CitrusMarketplace" and event == "Listed":
        token = _int(args.get("tokenId"))
        tree, lot = (token, None) if args.get("assetType") == "0" else (None, token)
    return schemas.HistoryLinksOut(
        tree_id=tree,
        season_id=_int(args.get("seasonId")),
        lot_id=lot,
        report_id=_int(args.get("reportId")),
        listing_id=_int(args.get("listingId")),
    )


def history(
    s: Session, chain_id: int, where: ColumnElement[bool], after: tuple[int, int] | None, fetch: int
) -> list[schemas.HistoryEntryOut]:
    state = s.get(IndexerState, chain_id)
    if state is None or state.projected_block < 0:
        return []
    clock = aliased(ChainEvent)
    day = (
        select(type_coerce(clock.args, JSONB)["newDay"].astext)
        .where(
            clock.chain_id == chain_id,
            clock.contract == "SimClock",
            clock.event_name == "DayAdvanced",
            tuple_(clock.block_number, clock.log_index)
            < tuple_(ChainEvent.block_number, ChainEvent.log_index),
        )
        .order_by(clock.block_number.desc(), clock.log_index.desc())
        .limit(1)
        .correlate(ChainEvent)
        .scalar_subquery()
    )
    query = select(ChainEvent, func.coalesce(day, literal("0"))).where(
        ChainEvent.chain_id == chain_id,
        tuple_(ChainEvent.block_number, ChainEvent.log_index)
        <= tuple_(literal(state.projected_block), literal(state.projected_log_index)),
        where,
    )
    if after is not None:
        query = query.where(tuple_(ChainEvent.block_number, ChainEvent.log_index) > after)
    rows = s.execute(query.order_by(ChainEvent.block_number, ChainEvent.log_index).limit(fetch)).all()
    return [
        schemas.HistoryEntryOut(
            block_number=e.block_number,
            log_index=e.log_index,
            tx_hash=e.tx_hash,
            tx_from=e.tx_from,
            day=int(sim_day),
            contract=e.contract,
            event=e.event_name,
            links=links(e.contract, e.event_name, e.args),
            args=e.args,
        )
        for e, sim_day in rows
    ]
