"""Read models derived from chain events (design doc §9, source "P").

Never written by the API. The indexer projector is the only writer, and every table listed in
PROJECTION_TABLES is wiped and replayed on rebuild or reorg.
"""

from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from citrus.db.base import Base, Grams, Uint32, Uint256, UintId

NO_EXPIRY = 2**32 - 1  # CitrusMarketplace.NO_EXPIRY


class RoleAssignment(Base):
    __tablename__ = "role_assignments"

    contract: Mapped[str] = mapped_column(String(40), primary_key=True)
    role: Mapped[str] = mapped_column(String(66), primary_key=True)
    account: Mapped[str] = mapped_column(String(42), primary_key=True)
    role_name: Mapped[str] = mapped_column(String(40))


class SimClockState(Base):
    __tablename__ = "sim_clock"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    today: Mapped[int] = mapped_column(Uint32, default=0)


class SimBalance(Base):
    __tablename__ = "sim_balances"

    account: Mapped[str] = mapped_column(String(42), primary_key=True)
    balance: Mapped[Decimal] = mapped_column(Uint256, default=0)


class SimAllowance(Base):
    """MockSIM.allowance(owner, spender) (M7.4). OZ v5 lowers it in `transferFrom` without an
    `Approval` event, so the spends are taken from the spenders' own events: the marketplace's
    `Purchased` and the spot exchange's `Settled` (the only SIM `transferFrom` callers). An
    unlimited (2**256 - 1) allowance is never lowered. `verify` compares with the chain."""

    __tablename__ = "sim_allowances"

    owner: Mapped[str] = mapped_column(String(42), primary_key=True)
    spender: Mapped[str] = mapped_column(String(42), primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Uint256)


class SimSupplyEvent(Base):
    __tablename__ = "sim_supply_events"

    block_number: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    log_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    to: Mapped[str] = mapped_column(String(42))
    amount: Mapped[Decimal] = mapped_column(Uint256)
    reason: Mapped[str] = mapped_column(Text)


class TreeOwnership(Base):
    __tablename__ = "tree_ownership"

    tree_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    crop_id: Mapped[int] = mapped_column(Integer)
    owner: Mapped[str] = mapped_column(String(42), index=True)
    approved: Mapped[str | None] = mapped_column(String(42))
    updated_block: Mapped[int] = mapped_column(BigInteger)
    # Owner-to-owner transfers so far (CitrusTreeNFT.transferCount): a tree listing dies when it moves.
    transfer_count: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class CropFreeze(Base):
    __tablename__ = "crop_freezes"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    frozen: Mapped[bool] = mapped_column(Boolean)
    # CitrusTreeNFT.snapshotCount: snapshots started for the crop; a tree buyer passes it to `buy`.
    snapshot_count: Mapped[int] = mapped_column(Uint32, default=0, server_default="0")


class OperatorApproval(Base):
    """ApprovalForAll on the tree NFT ("tree") or the harvest token ("harvest")."""

    __tablename__ = "operator_approvals"

    token: Mapped[str] = mapped_column(String(10), primary_key=True)
    owner: Mapped[str] = mapped_column(String(42), primary_key=True)
    operator: Mapped[str] = mapped_column(String(42), primary_key=True)
    approved: Mapped[bool] = mapped_column(Boolean)


class Season(Base):
    __tablename__ = "seasons"

    season_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    crop_id: Mapped[int] = mapped_column(Integer)
    marketing_year: Mapped[int] = mapped_column(Integer)
    location_id: Mapped[int] = mapped_column(Uint32)
    producer: Mapped[str] = mapped_column(String(42))
    window_start_day: Mapped[int] = mapped_column(Uint32)
    window_end_day: Mapped[int] = mapped_column(Uint32)
    plan_deadline_day: Mapped[int] = mapped_column(Uint32)
    daily_capacity: Mapped[int] = mapped_column(Integer)
    shelf_life_days: Mapped[int] = mapped_column(Uint32)
    storage_class: Mapped[int] = mapped_column(SmallInteger)
    state: Mapped[str] = mapped_column(String(20))
    tree_count: Mapped[int] = mapped_column(Uint32, default=0)
    snapshotted: Mapped[int] = mapped_column(Uint32, default=0)
    planned: Mapped[int] = mapped_column(Uint32, default=0)
    approved: Mapped[int] = mapped_column(Uint32, default=0)


class ProducerAgreement(Base):
    __tablename__ = "producer_agreements"

    season_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(20))
    beneficiary_share_bps: Mapped[int] = mapped_column(Integer)
    fixed_fee_wei: Mapped[Decimal] = mapped_column(Uint256)


class TreeSeason(Base):
    __tablename__ = "tree_seasons"

    season_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    tree_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    beneficiary: Mapped[str] = mapped_column(String(42), index=True)
    planned: Mapped[bool] = mapped_column(Boolean, default=False)
    harvest_day: Mapped[int | None] = mapped_column(Uint32)
    latest_report_id: Mapped[int | None] = mapped_column(UintId)
    # Service fee (M11, ADR-0013): what the agreement charges this tree (0 for a harvest share or the
    # producer's own tree), who paid it and when; the share forfeited on approval when it was not paid.
    fee_wei: Mapped[Decimal] = mapped_column(Uint256, default=Decimal(0), server_default="0")
    fee_payer: Mapped[str | None] = mapped_column(String(42))
    fee_paid_block: Mapped[int | None] = mapped_column(BigInteger)
    forfeited_grams: Mapped[int | None] = mapped_column(Grams)


class SeasonDayCapacity(Base):
    __tablename__ = "season_day_capacity"

    season_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    day: Mapped[int] = mapped_column(Uint32, primary_key=True, autoincrement=False)
    planned: Mapped[int] = mapped_column(Uint32, default=0)


class HarvestReport(Base):
    __tablename__ = "harvest_reports"

    report_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    season_id: Mapped[int] = mapped_column(UintId, index=True)
    tree_id: Mapped[int] = mapped_column(UintId)
    grams: Mapped[int] = mapped_column(Grams)
    grade: Mapped[int] = mapped_column(SmallInteger)
    report_hash: Mapped[str] = mapped_column(String(66), index=True)
    submitter: Mapped[str] = mapped_column(String(42))
    status: Mapped[str] = mapped_column(String(20))
    auditor: Mapped[str | None] = mapped_column(String(42))
    lot_id: Mapped[int | None] = mapped_column(UintId, index=True)
    beneficiary_grams: Mapped[int | None] = mapped_column(Grams)
    producer_grams: Mapped[int | None] = mapped_column(Grams)
    forfeited_grams: Mapped[int | None] = mapped_column(Grams)  # ShareForfeited (M11); None: kept
    reject_reason_hash: Mapped[str | None] = mapped_column(String(66))


class Lot(Base):
    __tablename__ = "lots"

    lot_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    lot_key: Mapped[str] = mapped_column(String(66), unique=True)
    crop_id: Mapped[int] = mapped_column(Integer)
    grade: Mapped[int] = mapped_column(SmallInteger)
    location_id: Mapped[int] = mapped_column(Uint32)
    harvest_week: Mapped[int] = mapped_column(Uint32)
    storage_class: Mapped[int] = mapped_column(SmallInteger)
    expiry_day: Mapped[int] = mapped_column(Uint32)
    total_supply: Mapped[int] = mapped_column(Grams, default=0)
    approved_grams: Mapped[int] = mapped_column(Grams, default=0)
    claimed_grams: Mapped[int] = mapped_column(Grams, default=0)
    # Every burn; the Hal-bought part of it is consumption, the rest is waste (expired stock cleared).
    burned_grams: Mapped[int] = mapped_column(Grams, default=0, server_default="0")
    consumed_grams: Mapped[int] = mapped_column(Grams, default=0, server_default="0")


class LotBalance(Base):
    __tablename__ = "lot_balances"

    lot_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    account: Mapped[str] = mapped_column(String(42), primary_key=True)
    balance: Mapped[int] = mapped_column(Grams, default=0)


class Claimable(Base):
    __tablename__ = "claimables"

    lot_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    account: Mapped[str] = mapped_column(String(42), primary_key=True)
    claimable: Mapped[int] = mapped_column(Grams, default=0)
    claimed: Mapped[int] = mapped_column(Grams, default=0)


class Listing(Base):
    __tablename__ = "listings"

    listing_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    seller: Mapped[str] = mapped_column(String(42), index=True)
    asset_type: Mapped[str] = mapped_column(String(10))
    token_id: Mapped[int] = mapped_column(UintId)
    remaining: Mapped[int] = mapped_column(Grams)
    price_per_unit: Mapped[Decimal] = mapped_column(Uint256)
    active: Mapped[bool] = mapped_column(Boolean)
    created_block: Mapped[int] = mapped_column(BigInteger)
    # Listing lifetime (ADR-0010). NO_EXPIRY (2**32 - 1) means no last day.
    valid_until_day: Mapped[int] = mapped_column(BigInteger, default=NO_EXPIRY, server_default=str(NO_EXPIRY))
    epoch: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    tree_transfers: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class SellerEpoch(Base):
    """CitrusMarketplace.sellerEpoch: listings made under an older epoch can no longer be bought."""

    __tablename__ = "seller_epochs"

    seller: Mapped[str] = mapped_column(String(42), primary_key=True)
    epoch: Mapped[int] = mapped_column(BigInteger)


class Trade(Base):
    __tablename__ = "trades"

    block_number: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    log_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    tx_hash: Mapped[str] = mapped_column(String(66))
    listing_id: Mapped[int] = mapped_column(UintId, index=True)
    buyer: Mapped[str] = mapped_column(String(42))
    seller: Mapped[str] = mapped_column(String(42))
    amount: Mapped[int] = mapped_column(Grams)
    total_price: Mapped[Decimal] = mapped_column(Uint256)
    fee: Mapped[Decimal] = mapped_column(Uint256)


class HalProduct(Base):
    __tablename__ = "hal_products"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    grade: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    ref_price_per_gram: Mapped[Decimal] = mapped_column(Uint256)
    daily_limit_grams: Mapped[int] = mapped_column(Grams)
    slope_bps: Mapped[int] = mapped_column(Integer)
    # Set when the reference came from the price feed (ReferenceSynced); cleared by configureProduct.
    ref_source_day: Mapped[int | None] = mapped_column(Uint32)
    ref_source_hash: Mapped[str | None] = mapped_column(String(66))
    # The feed report behind the reference was written by the oracle admin over the deviation limit
    # (PriceReported.adminOverride); None when the reference was not synced from the indexed feed.
    ref_admin_override: Mapped[bool | None] = mapped_column(Boolean)


class HalDailyFill(Base):
    __tablename__ = "hal_daily_fills"

    day: Mapped[int] = mapped_column(Uint32, primary_key=True, autoincrement=False)
    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    grade: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    grams: Mapped[int] = mapped_column(Grams, default=0)


class HalPurchase(Base):
    __tablename__ = "hal_purchases"

    block_number: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    log_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    seller: Mapped[str] = mapped_column(String(42), index=True)
    lot_id: Mapped[int] = mapped_column(UintId, index=True)
    crop_id: Mapped[int] = mapped_column(Integer)
    grade: Mapped[int] = mapped_column(SmallInteger)
    day: Mapped[int] = mapped_column(Uint32)
    grams: Mapped[int] = mapped_column(Grams)
    total_price: Mapped[Decimal] = mapped_column(Uint256)


class PriceFeedReport(Base):
    """Every accepted CitrusPriceFeed report (history)."""

    __tablename__ = "price_feed_reports"

    block_number: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    log_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    crop_id: Mapped[int] = mapped_column(Integer, index=True)
    grade: Mapped[int] = mapped_column(SmallInteger)
    day: Mapped[int] = mapped_column(Uint32)
    price_per_gram: Mapped[Decimal] = mapped_column(Uint256)
    source_hash: Mapped[str] = mapped_column(String(66))
    signer: Mapped[str] = mapped_column(String(42))
    admin_override: Mapped[bool] = mapped_column(Boolean)


class PriceFeedLatest(Base):
    __tablename__ = "price_feed_latest"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    grade: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    price_per_gram: Mapped[Decimal] = mapped_column(Uint256)
    day: Mapped[int] = mapped_column(Uint32)
    source_hash: Mapped[str] = mapped_column(String(66))
    admin_override: Mapped[bool] = mapped_column(Boolean, default=False)


class OracleConfig(Base):
    """Single row: the feed the Hal follows and the feed's freshness/deviation rules."""

    __tablename__ = "oracle_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    hal_feed: Mapped[str | None] = mapped_column(String(42))
    heartbeat_days: Mapped[int | None] = mapped_column(Uint32)
    max_deviation_bps: Mapped[int | None] = mapped_column(Integer)


class SpotSettlement(Base):
    """CitrusSpotSettlement.Settled: one settled fill of the spot exchange (M7.2, ADR-0009)."""

    __tablename__ = "spot_settlements"

    block_number: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    log_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    tx_hash: Mapped[str] = mapped_column(String(66))
    maker_hash: Mapped[str] = mapped_column(String(66), index=True)
    taker_hash: Mapped[str] = mapped_column(String(66), index=True)
    lot_id: Mapped[int] = mapped_column(UintId, index=True)
    buyer: Mapped[str] = mapped_column(String(42), index=True)
    seller: Mapped[str] = mapped_column(String(42), index=True)
    maker_side: Mapped[int] = mapped_column(SmallInteger)  # 0 = buy, 1 = sell
    amount: Mapped[int] = mapped_column(Grams)
    price_per_gram: Mapped[Decimal] = mapped_column(Uint256)  # the maker's price
    fee: Mapped[Decimal] = mapped_column(Uint256)  # paid by the taker


class SpotFailedFill(Base):
    """CitrusSpotSettlement.FillFailed: a fill the operator sent that did not settle ("busted")."""

    __tablename__ = "spot_failed_fills"

    block_number: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    log_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    tx_hash: Mapped[str] = mapped_column(String(66))
    maker_hash: Mapped[str] = mapped_column(String(66), index=True)
    taker_hash: Mapped[str] = mapped_column(String(66), index=True)
    lot_id: Mapped[int] = mapped_column(UintId, index=True)
    reason: Mapped[str] = mapped_column(Text)  # raw revert data, 0x-hex
    # Custom error decoded from `reason` with the contracts' ABIs; None if it is not one of theirs.
    error_name: Mapped[str | None] = mapped_column(String(64))


class SpotOrderState(Base):
    """What the chain knows of a signed spot order: CitrusSpotSettlement.filled and .cancelled."""

    __tablename__ = "spot_order_states"

    order_hash: Mapped[str] = mapped_column(String(66), primary_key=True)
    trader: Mapped[str] = mapped_column(String(42), index=True)
    filled: Mapped[int] = mapped_column(Grams, default=0)
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)


class SpotFee(Base):
    """CitrusSpotSettlement.feeBps: the taker fee in force, from `FeeSet` (the constructor emits it
    too). The order checks, the engine (through the bridge), the bots and the web read it here."""

    __tablename__ = "spot_fee"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    fee_bps: Mapped[int] = mapped_column(Integer)


class SpotEpoch(Base):
    """CitrusSpotSettlement.epoch: orders signed under an older epoch no longer settle."""

    __tablename__ = "spot_epochs"

    trader: Mapped[str] = mapped_column(String(42), primary_key=True)
    epoch: Mapped[int] = mapped_column(UintId)


PROJECTION_TABLES = [
    RoleAssignment,
    SimClockState,
    SimBalance,
    SimAllowance,
    SimSupplyEvent,
    TreeOwnership,
    CropFreeze,
    OperatorApproval,
    Season,
    ProducerAgreement,
    TreeSeason,
    SeasonDayCapacity,
    HarvestReport,
    Lot,
    LotBalance,
    Claimable,
    Listing,
    SellerEpoch,
    Trade,
    HalProduct,
    HalDailyFill,
    HalPurchase,
    PriceFeedReport,
    PriceFeedLatest,
    OracleConfig,
    SpotSettlement,
    SpotFailedFill,
    SpotOrderState,
    SpotEpoch,
    SpotFee,
]
