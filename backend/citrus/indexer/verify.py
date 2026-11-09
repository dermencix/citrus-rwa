"""Compares projection tables with live contract state via eth_call."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from web3 import Web3

from citrus.chain.registry import Registry
from citrus.db.models import (
    Claimable,
    CropFreeze,
    HalDailyFill,
    HalProduct,
    HarvestReport,
    Listing,
    Lot,
    LotBalance,
    OracleConfig,
    PriceFeedLatest,
    ProducerAgreement,
    RoleAssignment,
    Season,
    SellerEpoch,
    SimBalance,
    SimClockState,
    TreeOwnership,
    TreeSeason,
)
from citrus.indexer.handlers.market import ASSET_TYPES
from citrus.indexer.handlers.seasons import SEASON_STATES

REPORT_STATUSES = ["None", "Pending", "Approved", "Rejected"]


def verify(s: Session, registry: Registry) -> list[str]:
    """Returns a human-readable line per mismatch; empty means the database matches the chain."""
    diffs: list[str] = []

    def check(label: str, db_value: Any, chain_value: Any) -> None:
        if db_value != chain_value:
            diffs.append(f"{label}: db={db_value!r} chain={chain_value!r}")

    clock = registry.contract("SimClock")
    sim = registry.contract("MockSIM")
    trees = registry.contract("CitrusTreeNFT")
    harvest = registry.contract("CitrusHarvestToken")
    seasons = registry.contract("CitrusSeasonManager")
    market = registry.contract("CitrusMarketplace")
    cs = Web3.to_checksum_address

    state = s.get(SimClockState, 1)
    check("clock.today", state.today if state else 0, clock.functions.today().call())

    for row in s.scalars(select(RoleAssignment)):
        has = registry.contract(row.contract).functions.hasRole(row.role, cs(row.account)).call()
        check(f"role {row.contract}.{row.role_name} {row.account}", True, has)

    db_supply = 0
    for row in s.scalars(select(SimBalance)):
        db_supply += int(row.balance)
        check(f"SIM balance {row.account}", int(row.balance), sim.functions.balanceOf(cs(row.account)).call())
    check("SIM totalSupply", db_supply, sim.functions.totalSupply().call())

    for row in s.scalars(select(TreeOwnership)):
        check(f"tree {row.tree_id} owner", row.owner, trees.functions.ownerOf(row.tree_id).call().lower())
        transfers = trees.functions.transferCount(row.tree_id).call()
        check(f"tree {row.tree_id} transfers", row.transfer_count, transfers)
        check(f"tree {row.tree_id} crop", row.crop_id, trees.functions.cropOf(row.tree_id).call())
    for freeze in s.scalars(select(CropFreeze)):
        check(
            f"crop {freeze.crop_id} freeze",
            (freeze.frozen, freeze.snapshot_count),
            (
                trees.functions.cropFrozen(freeze.crop_id).call(),
                trees.functions.snapshotCount(freeze.crop_id).call(),
            ),
        )

    lot_supply = harvest.get_function_by_signature("totalSupply(uint256)")
    for lot in s.scalars(select(Lot)):
        spec = harvest.functions.lotSpec(lot.lot_id).call()
        check(
            f"lot {lot.lot_id} spec",
            (lot.crop_id, lot.grade, lot.location_id, lot.harvest_week, lot.storage_class, lot.expiry_day),
            tuple(spec),
        )
        check(f"lot {lot.lot_id} totalSupply", lot.total_supply, lot_supply(lot.lot_id).call())
        check(
            f"lot {lot.lot_id} approved",
            lot.approved_grams,
            seasons.functions.lotApprovedGrams(lot.lot_id).call(),
        )
        check(
            f"lot {lot.lot_id} claimed",
            lot.claimed_grams,
            seasons.functions.lotClaimedGrams(lot.lot_id).call(),
        )
    for row in s.scalars(select(LotBalance)):
        chain = harvest.functions.balanceOf(cs(row.account), row.lot_id).call()
        check(f"lot {row.lot_id} balance {row.account}", row.balance, chain)
    for row in s.scalars(select(Claimable)):
        chain = seasons.functions.claimable(row.lot_id, cs(row.account)).call()
        check(f"lot {row.lot_id} claimable {row.account}", row.claimable, chain)

    for season in s.scalars(select(Season)):
        (cfg, state_index, tree_count, snapshotted, planned, approved) = seasons.functions.getSeason(
            season.season_id
        ).call()
        check(f"season {season.season_id} state", season.state, SEASON_STATES[state_index])
        agreement = s.get(ProducerAgreement, season.season_id)
        check(
            f"season {season.season_id} config",
            (
                season.crop_id,
                season.marketing_year,
                season.location_id,
                season.producer,
                season.window_start_day,
                season.window_end_day,
                season.plan_deadline_day,
                season.daily_capacity,
                season.shelf_life_days,
                season.storage_class,
                agreement.beneficiary_share_bps if agreement else None,
            ),
            (*cfg[:3], cfg[3].lower(), *cfg[4:10], cfg[10][1]),
        )
        check(
            f"season {season.season_id} counters",
            (season.tree_count, season.snapshotted, season.planned, season.approved),
            (tree_count, snapshotted, planned, approved),
        )
    for ts in s.scalars(select(TreeSeason)):
        beneficiary, harvest_day, planned, latest_report = seasons.functions.getTreeSeason(
            ts.season_id, ts.tree_id
        ).call()
        check(
            f"season {ts.season_id} tree {ts.tree_id}",
            (ts.beneficiary, ts.harvest_day if ts.planned else 0, ts.planned, ts.latest_report_id or 0),
            (beneficiary.lower(), harvest_day, planned, latest_report),
        )

    for report in s.scalars(select(HarvestReport)):
        r = seasons.functions.getReport(report.report_id).call()
        check(
            f"report {report.report_id}",
            (
                report.grams,
                report.grade,
                report.submitter,
                (report.auditor or "0x" + "0" * 40),
                REPORT_STATUSES.index(report.status),
                report.lot_id or 0,
            ),
            (r[2], r[3], r[5].lower(), r[6].lower(), r[7], r[8]),
        )

    for listing in s.scalars(select(Listing)):
        (seller, asset_type, token_id, remaining, price, active, valid_until, epoch, transfers) = (
            market.functions.getListing(listing.listing_id).call()
        )
        check(
            f"listing {listing.listing_id}",
            (
                listing.seller,
                listing.asset_type,
                listing.token_id,
                listing.remaining,
                int(listing.price_per_unit),
                listing.active,
                listing.valid_until_day,
                listing.epoch,
                listing.tree_transfers,
            ),
            (
                seller.lower(),
                ASSET_TYPES[asset_type],
                token_id,
                remaining,
                price,
                active,
                valid_until,
                epoch,
                transfers,
            ),
        )
    for row in s.scalars(select(SellerEpoch)):
        check(f"seller epoch {row.seller}", row.epoch, market.functions.sellerEpoch(cs(row.seller)).call())

    hal = registry.contract("HalBuyer")
    for product in s.scalars(select(HalProduct)):
        ref, limit, slope = hal.functions.product(product.crop_id, product.grade).call()
        check(
            f"hal product {product.crop_id}/{product.grade}",
            (int(product.ref_price_per_gram), product.daily_limit_grams, product.slope_bps),
            (ref, limit, slope),
        )
    for fill in s.scalars(select(HalDailyFill)):
        chain = hal.functions.boughtOn(fill.day, fill.crop_id, fill.grade).call()
        check(f"hal day {fill.day} {fill.crop_id}/{fill.grade}", fill.grams, chain)

    feed = registry.contract("CitrusPriceFeed")
    cfg = s.get(OracleConfig, 1)
    check(
        "oracle config",
        (cfg.hal_feed, cfg.heartbeat_days, cfg.max_deviation_bps) if cfg else (None, None, None),
        (
            hal.functions.priceFeed().call().lower(),
            feed.functions.heartbeatDays().call(),
            feed.functions.maxDeviationBps().call(),
        ),
    )
    for latest in s.scalars(select(PriceFeedLatest)):
        price, day, source_hash = feed.functions.latest(latest.crop_id, latest.grade).call()
        check(
            f"feed {latest.crop_id}/{latest.grade}",
            (int(latest.price_per_gram), latest.day, latest.source_hash),
            (price, day, "0x" + bytes(source_hash).hex()),
        )

    return diffs
