"""Compares projection tables with contract state via eth_call (ADR-0001).

Two directions are checked:
- every projection row matches the chain;
- every row that SHOULD exist does: identities come from the contracts' counters (seasons, reports,
  listings, lots) or, where there is no counter, from the raw events (roles, balances, trees,
  approvals, epochs, Hal products, feed prices), and per-day capacity is compared for every window day.

All chain reads are pinned to one block: the indexer's last ingested block. The comparison is only
meaningful if that block is still canonical and every stored event up to it has been projected;
otherwise that is reported instead of mixing different moments of a moving chain.
"""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session
from web3 import Web3

from citrus.chain.registry import CONTRACT_NAMES, Registry
from citrus.db.models import (
    ChainEvent,
    Claimable,
    CropFreeze,
    HalDailyFill,
    HalProduct,
    HarvestReport,
    IndexerState,
    Listing,
    Lot,
    LotBalance,
    OperatorApproval,
    OracleConfig,
    PriceFeedLatest,
    ProducerAgreement,
    RoleAssignment,
    Season,
    SeasonDayCapacity,
    SellerEpoch,
    SimBalance,
    SimClockState,
    TreeOwnership,
    TreeSeason,
)
from citrus.indexer.handlers import ZERO_ADDRESS
from citrus.indexer.handlers.market import ASSET_TYPES
from citrus.indexer.handlers.seasons import SEASON_STATES
from citrus.indexer.ingest import _chain_hash

REPORT_STATUSES = ["None", "Pending", "Approved", "Rejected"]
TOKEN_CONTRACTS = {"tree": "CitrusTreeNFT", "harvest": "CitrusHarvestToken"}


def verify(s: Session, registry: Registry) -> list[str]:
    """Returns a human-readable line per mismatch; empty means the database matches the chain."""
    diffs: list[str] = []

    def check(label: str, db_value: Any, chain_value: Any) -> None:
        if db_value != chain_value:
            diffs.append(f"{label}: db={db_value!r} chain={chain_value!r}")

    chain_id = registry.deployment.chain_id
    state = s.get(IndexerState, chain_id)
    if state is None or state.last_ingested_block is None:
        return ["indexer has not ingested any block yet"]
    pinned = state.last_ingested_block
    if _chain_hash(registry, pinned) != state.last_ingested_hash:
        return [f"indexed block {pinned} is no longer on the chain (reorg not processed yet)"]
    behind = s.scalar(
        select(func.count())
        .select_from(ChainEvent)
        .where(
            ChainEvent.chain_id == chain_id,
            ChainEvent.block_number <= pinned,
            tuple_(ChainEvent.block_number, ChainEvent.log_index)
            > tuple_(state.projected_block, state.projected_log_index),
        )
    )
    if behind:
        return [f"{behind} stored event(s) up to block {pinned} are not projected yet"]

    def at(fn: Any) -> Any:
        return fn.call(block_identifier=pinned)

    def events(contract: str, *names: str) -> Iterable[dict[str, Any]]:
        rows = s.scalars(
            select(ChainEvent.args).where(
                ChainEvent.chain_id == chain_id,
                ChainEvent.contract == contract,
                ChainEvent.event_name.in_(names),
            )
        )
        return list(rows)

    clock = registry.contract("SimClock")
    sim = registry.contract("MockSIM")
    trees = registry.contract("CitrusTreeNFT")
    harvest = registry.contract("CitrusHarvestToken")
    seasons = registry.contract("CitrusSeasonManager")
    market = registry.contract("CitrusMarketplace")
    hal = registry.contract("HalBuyer")
    feed = registry.contract("CitrusPriceFeed")
    cs = Web3.to_checksum_address

    clock_state = s.get(SimClockState, 1)
    check("clock.today", clock_state.today if clock_state else 0, at(clock.functions.today()))

    # ---------------------------------------------------------------- roles
    roles = {(r.contract, r.role, r.account) for r in s.scalars(select(RoleAssignment))}
    candidates = set(roles)
    for contract in CONTRACT_NAMES:
        for a in events(contract, "RoleGranted", "RoleRevoked"):
            candidates.add((contract, a["role"], a["account"]))
    for contract, role, account in sorted(candidates):
        has = at(registry.contract(contract).functions.hasRole(role, cs(account)))
        check(f"role {contract} {role} {account}", (contract, role, account) in roles, has)

    # ---------------------------------------------------------------- SIM
    sim_rows = {r.account: int(r.balance) for r in s.scalars(select(SimBalance))}
    accounts = set(sim_rows)
    for a in events("MockSIM", "Transfer"):
        accounts.update({a["from"], a["to"]})
    accounts.discard(ZERO_ADDRESS)
    for account in sorted(accounts):
        check(f"SIM balance {account}", sim_rows.get(account, 0), at(sim.functions.balanceOf(cs(account))))
    check("SIM totalSupply", sum(sim_rows.values()), at(sim.functions.totalSupply()))

    # ---------------------------------------------------------------- trees
    tree_rows = {r.tree_id: r for r in s.scalars(select(TreeOwnership))}
    tree_ids = set(tree_rows)
    for a in events("CitrusTreeNFT", "Transfer", "TreeMinted"):
        tree_ids.add(int(a.get("tokenId", a.get("treeId", 0))))
    tree_ids.discard(0)
    for tree_id in sorted(tree_ids):
        row = tree_rows.get(tree_id)
        try:
            owner = at(trees.functions.ownerOf(tree_id)).lower()
        except Exception:  # burned or never minted: no row expected
            check(f"tree {tree_id} exists", row is not None, False)
            continue
        if row is None:
            diffs.append(f"tree {tree_id}: missing ownership row (chain owner {owner})")
            continue
        approved = at(trees.functions.getApproved(tree_id)).lower()
        check(
            f"tree {tree_id}",
            (row.owner, row.crop_id, row.transfer_count, row.approved or ZERO_ADDRESS),
            (
                owner,
                at(trees.functions.cropOf(tree_id)),
                at(trees.functions.transferCount(tree_id)),
                approved,
            ),
        )
    freezes = {r.crop_id: r for r in s.scalars(select(CropFreeze))}
    crops = set(freezes) | {int(a["cropId"]) for a in events("CitrusTreeNFT", "CropFrozenSet")}
    for crop_id in sorted(crops):
        row = freezes.get(crop_id)
        check(
            f"crop {crop_id} freeze",
            (row.frozen, row.snapshot_count) if row else (False, 0),
            (at(trees.functions.cropFrozen(crop_id)), at(trees.functions.snapshotCount(crop_id))),
        )

    # ---------------------------------------------------------------- operator approvals
    approvals = {(r.token, r.owner, r.operator): r.approved for r in s.scalars(select(OperatorApproval))}
    pairs = set(approvals)
    for token, contract in TOKEN_CONTRACTS.items():
        for a in events(contract, "ApprovalForAll"):
            pairs.add((token, a.get("owner") or a["account"], a["operator"]))
    for token, owner, operator in sorted(pairs):
        token_contract = registry.contract(TOKEN_CONTRACTS[token])
        chain = at(token_contract.functions.isApprovedForAll(cs(owner), cs(operator)))
        db_value = approvals.get((token, owner, operator), False)
        check(f"{token} approval {owner} -> {operator}", db_value, chain)

    # ---------------------------------------------------------------- lots and balances
    lot_rows = {r.lot_id: r for r in s.scalars(select(Lot))}
    lot_count = at(harvest.functions.lotCount())
    check("lot count", len(lot_rows), lot_count)
    lot_supply = harvest.get_function_by_signature("totalSupply(uint256)")
    for lot_id in range(1, lot_count + 1):
        lot = lot_rows.get(lot_id)
        if lot is None:
            diffs.append(f"lot {lot_id}: missing row")
            continue
        check(
            f"lot {lot_id}",
            (
                (
                    lot.crop_id,
                    lot.grade,
                    lot.location_id,
                    lot.harvest_week,
                    lot.storage_class,
                    lot.expiry_day,
                ),
                lot.total_supply,
                lot.approved_grams,
                lot.claimed_grams,
            ),
            (
                tuple(at(harvest.functions.lotSpec(lot_id))),
                at(lot_supply(lot_id)),
                at(seasons.functions.lotApprovedGrams(lot_id)),
                at(seasons.functions.lotClaimedGrams(lot_id)),
            ),
        )
    balances = {(r.lot_id, r.account): r.balance for r in s.scalars(select(LotBalance))}
    holders = set(balances)
    for a in events("CitrusHarvestToken", "TransferSingle", "TransferBatch"):
        ids = [a["id"]] if "id" in a else a["ids"]
        for lot_id in ids:
            for account in (a["from"], a["to"]):
                if account != ZERO_ADDRESS:
                    holders.add((int(lot_id), account))
    for lot_id, account in sorted(holders):
        chain = at(harvest.functions.balanceOf(cs(account), lot_id))
        check(f"lot {lot_id} balance {account}", balances.get((lot_id, account), 0), chain)

    claimables = list(s.scalars(select(Claimable)))
    open_by_lot: dict[int, int] = {}
    for row in claimables:
        chain = at(seasons.functions.claimable(row.lot_id, cs(row.account)))
        check(f"lot {row.lot_id} claimable {row.account}", row.claimable, chain)
        open_by_lot[row.lot_id] = open_by_lot.get(row.lot_id, 0) + row.claimable
    for lot_id in range(1, lot_count + 1):
        # A missing claimable row shows up here: approved = still claimable + claimed.
        approved_chain = at(seasons.functions.lotApprovedGrams(lot_id))
        open_chain = approved_chain - at(seasons.functions.lotClaimedGrams(lot_id))
        check(f"lot {lot_id} open claimable total", open_by_lot.get(lot_id, 0), open_chain)

    # ---------------------------------------------------------------- seasons
    season_rows = {r.season_id: r for r in s.scalars(select(Season))}
    season_count = at(seasons.functions.seasonCount())
    check("season count", len(season_rows), season_count)
    tree_seasons: dict[int, list[TreeSeason]] = {}
    for ts in s.scalars(select(TreeSeason)):
        tree_seasons.setdefault(ts.season_id, []).append(ts)
    capacity_rows = {(r.season_id, r.day): r.planned for r in s.scalars(select(SeasonDayCapacity))}
    for season_id in range(1, season_count + 1):
        season = season_rows.get(season_id)
        if season is None:
            diffs.append(f"season {season_id}: missing row")
            continue
        (cfg, state_index, tree_count, snapshotted, planned, approved) = at(
            seasons.functions.getSeason(season_id)
        )
        check(f"season {season_id} state", season.state, SEASON_STATES[state_index])
        agreement = s.get(ProducerAgreement, season_id)
        check(
            f"season {season_id} config",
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
            f"season {season_id} counters",
            (season.tree_count, season.snapshotted, season.planned, season.approved),
            (tree_count, snapshotted, planned, approved),
        )
        rows = tree_seasons.get(season_id, [])
        check(f"season {season_id} recorded trees", len(rows), snapshotted)
        for ts in rows:
            beneficiary, harvest_day, is_planned, latest_report = at(
                seasons.functions.getTreeSeason(season_id, ts.tree_id)
            )
            check(
                f"season {season_id} tree {ts.tree_id}",
                (ts.beneficiary, ts.harvest_day if ts.planned else 0, ts.planned, ts.latest_report_id or 0),
                (beneficiary.lower(), harvest_day, is_planned, latest_report),
            )
        for day in range(cfg[4], cfg[5] + 1):
            chain = at(seasons.functions.plannedOnDay(season_id, day))
            check(f"season {season_id} day {day} planned", capacity_rows.get((season_id, day), 0), chain)

    # ---------------------------------------------------------------- reports
    report_rows = {r.report_id: r for r in s.scalars(select(HarvestReport))}
    report_count = at(seasons.functions.reportCount())
    check("report count", len(report_rows), report_count)
    for report_id in range(1, report_count + 1):
        report = report_rows.get(report_id)
        if report is None:
            diffs.append(f"report {report_id}: missing row")
            continue
        r = at(seasons.functions.getReport(report_id))
        check(
            f"report {report_id}",
            (
                report.season_id,
                report.tree_id,
                report.grams,
                report.grade,
                report.submitter,
                (report.auditor or ZERO_ADDRESS),
                REPORT_STATUSES.index(report.status),
                report.lot_id or 0,
            ),
            (r[0], r[1], r[2], r[3], r[5].lower(), r[6].lower(), r[7], r[8]),
        )

    # ---------------------------------------------------------------- market
    listing_rows = {r.listing_id: r for r in s.scalars(select(Listing))}
    listing_count = at(market.functions.listingCount())
    check("listing count", len(listing_rows), listing_count)
    for listing_id in range(1, listing_count + 1):
        listing = listing_rows.get(listing_id)
        if listing is None:
            diffs.append(f"listing {listing_id}: missing row")
            continue
        (seller, asset_type, token_id, remaining, price, active, valid_until, epoch, transfers) = at(
            market.functions.getListing(listing_id)
        )
        check(
            f"listing {listing_id}",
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
    epochs = {r.seller: r.epoch for r in s.scalars(select(SellerEpoch))}
    sellers = set(epochs) | {a["seller"] for a in events("CitrusMarketplace", "SellerEpochIncremented")}
    for seller in sorted(sellers):
        check(f"seller epoch {seller}", epochs.get(seller, 0), at(market.functions.sellerEpoch(cs(seller))))

    # ---------------------------------------------------------------- Hal and feed
    products = {(r.crop_id, r.grade): r for r in s.scalars(select(HalProduct))}
    product_events = events("HalBuyer", "ProductConfigured", "ReferenceSynced")
    keys = set(products) | {(int(a["cropId"]), int(a["grade"])) for a in product_events}
    for crop_id, grade in sorted(keys):
        product = products.get((crop_id, grade))
        check(
            f"hal product {crop_id}/{grade}",
            (int(product.ref_price_per_gram), product.daily_limit_grams, product.slope_bps)
            if product
            else None,
            tuple(at(hal.functions.product(crop_id, grade))),
        )
    fills = {(r.day, r.crop_id, r.grade): r.grams for r in s.scalars(select(HalDailyFill))}
    fill_keys = set(fills) | {
        (int(a["day"]), int(a["cropId"]), int(a["grade"])) for a in events("HalBuyer", "HalPurchase")
    }
    for day, crop_id, grade in sorted(fill_keys):
        check(
            f"hal day {day} {crop_id}/{grade}",
            fills.get((day, crop_id, grade), 0),
            at(hal.functions.boughtOn(day, crop_id, grade)),
        )

    cfg_row = s.get(OracleConfig, 1)
    check(
        "oracle config",
        (cfg_row.hal_feed, cfg_row.heartbeat_days, cfg_row.max_deviation_bps)
        if cfg_row
        else (None, None, None),
        (
            at(hal.functions.priceFeed()).lower(),
            at(feed.functions.heartbeatDays()),
            at(feed.functions.maxDeviationBps()),
        ),
    )
    latest_rows = {(r.crop_id, r.grade): r for r in s.scalars(select(PriceFeedLatest))}
    feed_keys = set(latest_rows) | {
        (int(a["cropId"]), int(a["grade"])) for a in events("CitrusPriceFeed", "PriceReported")
    }
    for crop_id, grade in sorted(feed_keys):
        row = latest_rows.get((crop_id, grade))
        price, day, source_hash = at(feed.functions.latest(crop_id, grade))
        check(
            f"feed {crop_id}/{grade}",
            (int(row.price_per_gram), row.day, row.source_hash) if row else None,
            (price, day, "0x" + bytes(source_hash).hex()),
        )

    return diffs
