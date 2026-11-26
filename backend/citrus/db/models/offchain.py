"""Off-chain authoritative tables (design doc §9, source "O")."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from citrus.db.base import Base, Uint32, Uint256, UintId

JsonB = JSON().with_variant(JSONB(), "postgresql")


class Scenario(Base):
    """The loaded scenario. Single row: day 0 of SimClock is `start_date`."""

    __tablename__ = "scenario"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    name: Mapped[str] = mapped_column(String(100))
    start_date: Mapped[date]


class Actor(Base):
    """Named simulation accounts from the scenario (Anvil accounts by index). Drives the web app's
    local account switcher and the terminal's bot labels; carries no permission — roles live on
    chain."""

    __tablename__ = "actors"

    address: Mapped[str] = mapped_column(String(42), primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    label: Mapped[str] = mapped_column(String(60))
    hint: Mapped[str] = mapped_column(String(80))
    anvil_index: Mapped[int] = mapped_column(SmallInteger)
    # M8.6: "market_maker", "bot" (a simulation bot) or None (a person or a role).
    kind: Mapped[str | None] = mapped_column(String(20), default=None)


class HarvestRiskDay(Base):
    """M6.2 (ADR-0005): the expected harvest risk of one window day of a crop season, from the
    climatology of the years before the one being played. Written only by `citrus simulate`; the
    realized weather is never stored here, so the API cannot show the future."""

    __tablename__ = "harvest_risk_days"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    marketing_year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    day: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    profile: Mapped[str] = mapped_column(String(20))
    survival: Mapped[Decimal] = mapped_column(Numeric(8, 6))  # expected share of the fruit left
    p_a: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    p_b: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    p_c: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    p_rain: Mapped[Decimal] = mapped_column(Numeric(8, 6))  # P(no harvest: rain day)
    p_frost: Mapped[Decimal] = mapped_column(Numeric(8, 6))  # P(damaging frost night)
    p_crack: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    reference_from: Mapped[int] = mapped_column(SmallInteger)  # first marketing year averaged
    reference_to: Mapped[int] = mapped_column(SmallInteger)  # last one (before the played year)


class HarvestRecommendation(Base):
    """M6.4 (ADR-0007): the decision panel's harvest recommendation for one crop season, as of the
    season's opening (only data known then). Written by `citrus simulate` (or `citrus plan demo`);
    `realized` is filled only after the season is finalized (`simulate` or `citrus plan track`)."""

    __tablename__ = "harvest_recommendations"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    marketing_year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    as_of_day: Mapped[int] = mapped_column(Integer)  # SimClock day of the decision
    as_of_date: Mapped[date | None]  # the real date it stands for
    window_start_day: Mapped[int] = mapped_column(Integer)
    model_version: Mapped[str] = mapped_column(String(20))
    input_hash: Mapped[str] = mapped_column(String(66))
    source: Mapped[str] = mapped_column(String(20))  # simulate | demo
    scenarios: Mapped[int] = mapped_column(Integer)
    weather_from: Mapped[int | None] = mapped_column(SmallInteger)
    weather_to: Mapped[int | None] = mapped_column(SmallInteger)
    price_years: Mapped[list[int]] = mapped_column(JsonB)
    alpha: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    splits: Mapped[dict[str, Any]] = mapped_column(JsonB)  # lambda -> {days: [[day, share]], mean, tail}
    realized: Mapped[list[list[float]] | None] = mapped_column(JsonB)  # [[day, SIM per kg]]
    realized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HarvestRecommendationDay(Base):
    """M6.4: per window day, what the recommendation stands on (expected values over the scenarios)."""

    __tablename__ = "harvest_recommendation_days"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    marketing_year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    day: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    mean: Mapped[Decimal] = mapped_column(Numeric(12, 6))  # E[R], SIM per expected kg
    tail90: Mapped[Decimal] = mapped_column(Numeric(12, 6))  # mean of the worst 10%
    tail95: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    p_loss: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    price_b: Mapped[Decimal] = mapped_column(Numeric(12, 6))  # E[grade-B price], SIM per kg
    survival: Mapped[Decimal] = mapped_column(Numeric(8, 6))
    quality: Mapped[Decimal] = mapped_column(Numeric(8, 6))  # E[grade price factor vs B]
    p_rain: Mapped[Decimal] = mapped_column(Numeric(8, 6))


class ValuationBasis(Base):
    """§11.3 (ADR-0008): what one expected kg of a crop's next season brings, as of one SimClock day
    (the lambda = 0 split of the M6.3 scenarios built with only data known then). Written by
    `citrus simulate` at day 0 and at each season opening; the API reads the latest one <= today."""

    __tablename__ = "valuation_bases"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    as_of_day: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    as_of_date: Mapped[date | None]  # the real date it stands for
    marketing_year: Mapped[int] = mapped_column(Integer)  # season the scenarios were built for
    model_version: Mapped[str] = mapped_column(String(20))
    input_hash: Mapped[str] = mapped_column(String(66))
    scenarios: Mapped[int] = mapped_column(Integer)
    price_years: Mapped[list[int]] = mapped_column(JsonB)
    value_per_kg: Mapped[Decimal] = mapped_column(Numeric(12, 6))  # SIM per expected kg
    tail_per_kg: Mapped[Decimal] = mapped_column(Numeric(12, 6))  # worst-10% mean of the same split
    discount_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    max_age: Mapped[int] = mapped_column(SmallInteger)
    share_bps: Mapped[int] = mapped_column(Integer)  # beneficiary share used for future seasons
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TreeValuation(Base):
    """§11.3: one tree's expected cash flows from a `ValuationBasis` (one row per tree and basis).
    `flows` = [[marketing_year, cash day, expected grams, net SIM-wei as a decimal string]]."""

    __tablename__ = "tree_valuations"

    tree_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    as_of_day: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    crop_id: Mapped[int] = mapped_column(Integer, index=True)
    flows: Mapped[list[list[Any]]] = mapped_column(JsonB)


class PriceObservation(Base):
    """Reference price series per scenario day: simulated (`sim:*`), real (`halgov`) or gap-filled
    (`model-fill`)."""

    __tablename__ = "price_observations"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    grade: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    day: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    price_per_gram_wei: Mapped[Decimal] = mapped_column(Uint256)
    source: Mapped[str] = mapped_column(String(40))
    # Content hash of the market rows behind a real price (the feed report's sourceHash), if any.
    source_ref: Mapped[str | None] = mapped_column(String(66))
    # The real date whose price this day replays (`replay` / `bootstrap`); NULL for model prices. The
    # price forecast shown on this day may only use data known by then (ADR-0004).
    real_date: Mapped[date | None]


class Crop(Base):
    __tablename__ = "crops"

    crop_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    variety: Mapped[str] = mapped_column(String(80))
    # Real-data scenarios (M5): which Hal series stands for the crop, and why if it is not its own.
    market_source: Mapped[str | None] = mapped_column(Text)
    market_note: Mapped[str | None] = mapped_column(Text)


class Orchard(Base):
    __tablename__ = "orchards"

    orchard_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(120))
    location_id: Mapped[int] = mapped_column(Integer, unique=True)
    region: Mapped[str] = mapped_column(String(120))
    producer_address: Mapped[str] = mapped_column(String(42))


class Tree(Base):
    """Immutable tree traits. Ownership lives on chain (see projections.TreeOwnership)."""

    __tablename__ = "trees"

    tree_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    orchard_id: Mapped[int] = mapped_column(ForeignKey("orchards.orchard_id"))
    crop_id: Mapped[int] = mapped_column(ForeignKey("crops.crop_id"))
    planting_year: Mapped[int] = mapped_column(SmallInteger)
    expected_yield_kg: Mapped[int] = mapped_column(Integer)
    # Latest published version of this tree's metadata document (MetadataDocument).
    metadata_version: Mapped[int] = mapped_column(SmallInteger, default=1)


class MetadataDocument(Base):
    """Published NFT metadata (design doc §7.5): one immutable row per content version; a change
    of content is a new version, never an update. Written by `citrus seed` / `citrus simulate`
    (trees) and the indexer (lots); the API only reads."""

    __tablename__ = "metadata_documents"

    kind: Mapped[str] = mapped_column(String(10), primary_key=True)  # "tree" | "lot"
    token_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    content_hash: Mapped[str] = mapped_column(String(64))  # sha256 of the canonical JSON
    document: Mapped[dict[str, Any]] = mapped_column(JsonB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FarmOperation(Base):
    __tablename__ = "farm_operations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tree_id: Mapped[int] = mapped_column(ForeignKey("trees.tree_id"), index=True)
    day: Mapped[int] = mapped_column(Uint32)
    operation_type: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[str | None] = mapped_column(String(80))
    cost_wei: Mapped[Decimal] = mapped_column(Uint256, default=0)
    notes: Mapped[str | None] = mapped_column(Text)
    evidence_ref: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str] = mapped_column(String(42))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReportEvidence(Base):
    """Full harvest report document; its keccak hash is what the producer submits on chain."""

    __tablename__ = "report_evidence"

    report_hash: Mapped[str] = mapped_column(String(66), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonB)
    created_by: Mapped[str] = mapped_column(String(42))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FeedEvidence(Base):
    """The data behind a price feed report; its keccak hash is the report's `sourceHash` (ADR-0003)."""

    __tablename__ = "feed_evidence"

    source_hash: Mapped[str] = mapped_column(String(66), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EngineLog(Base):
    """The spot matching engine's ordered event log (M7.3, ADR-0009). Written only by the Rust
    engine (`engine/`), one row per applied command, before the command is acknowledged; the
    engine rebuilds its books from it on start. Declared here so Alembic owns the schema. Not a
    projection: rebuilds and reorgs never touch it. The engine never reads a clock: `logged_at` is
    the database's default at insert (M7.6.3), read only by the market quality measures."""

    __tablename__ = "engine_log"

    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    command: Mapped[dict[str, Any]] = mapped_column(JsonB)
    events: Mapped[list[Any]] = mapped_column(JsonB)
    engine_version: Mapped[str] = mapped_column(Text)
    logged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SpotSettleBatch(Base):
    """One `settle` transaction of the operator (`citrus settle`, M7.4). Written before the
    transaction is sent (with the nonce it will use), then signed and recorded with its hash
    before it goes out, so neither a crash nor an answer lost on the way back sends a fill twice:
    recovery looks the transaction up by its hash (or, for a batch not signed yet, by the nonce)."""

    __tablename__ = "spot_settle_batches"

    batch_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nonce: Mapped[int] = mapped_column(BigInteger)
    from_block: Mapped[int] = mapped_column(BigInteger)
    tx_hash: Mapped[str | None] = mapped_column(String(66))
    # The signed transaction (0x-hex): a resend after an unknown outcome sends these same bytes.
    raw_tx: Mapped[str | None] = mapped_column(Text)
    # sending (recorded; once signed, maybe sent) -> sent (the node has it) -> done
    # | failed (the node refused it, or the whole tx reverted)
    status: Mapped[str] = mapped_column(String(10))


class SpotFill(Base):
    """A fill of the matching engine and where its settlement stands (M7.4). Written only by
    `citrus settle`: matched -> sending -> settled | busted. The engine is the source of the orders;
    this table is the operator's state. `fill_id` is the engine's."""

    __tablename__ = "spot_fills"

    fill_id: Mapped[int] = mapped_column(UintId, primary_key=True, autoincrement=False)
    lot_id: Mapped[int] = mapped_column(UintId, index=True)
    maker_hash: Mapped[str] = mapped_column(String(66), index=True)
    taker_hash: Mapped[str] = mapped_column(String(66), index=True)
    maker_side: Mapped[int] = mapped_column(SmallInteger)
    buyer: Mapped[str] = mapped_column(String(42), index=True)
    seller: Mapped[str] = mapped_column(String(42), index=True)
    amount: Mapped[int] = mapped_column(UintId)
    price_per_gram: Mapped[Decimal] = mapped_column(Uint256)
    fee_preview: Mapped[Decimal] = mapped_column(Uint256)
    status: Mapped[str] = mapped_column(String(10), index=True)
    batch_id: Mapped[int | None] = mapped_column(Integer)
    batch_index: Mapped[int | None] = mapped_column(Integer)
    tx_hash: Mapped[str | None] = mapped_column(String(66))
    error_name: Mapped[str | None] = mapped_column(String(64))
    culprit: Mapped[str | None] = mapped_column(String(6))
    # When the operator saw the fill, sent its batch, and read its result (M7.6.3); the block of
    # the result. Wall-clock times of the operator, for the settlement latency measures.
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled_block: Mapped[int | None] = mapped_column(BigInteger)


class ExchangeBridgeState(Base):
    """Single row: the chain the engine's state belongs to and the operator's cursors (M7.4)."""

    __tablename__ = "exchange_bridge_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    # chain_id:start_block_hash of the indexed deployment (X-Citrus-Deployment).
    deployment: Mapped[str] = mapped_column(String(80))
    # Last `OrderCancelled` passed to the engine.
    cancel_block: Mapped[int] = mapped_column(BigInteger, default=-1)
    cancel_log_index: Mapped[int] = mapped_column(Integer, default=-1)


class SimulationRun(Base):
    __tablename__ = "simulation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seed: Mapped[int] = mapped_column(Integer)
    params_hash: Mapped[str] = mapped_column(String(66))
    summary: Mapped[dict[str, Any] | None] = mapped_column(JsonB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    """Identity is the wallet address (SIWE); created on first sign-in."""

    __tablename__ = "users"

    address: Mapped[str] = mapped_column(String(42), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuthNonce(Base):
    __tablename__ = "auth_nonces"

    nonce: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuthSession(Base):
    """Server-side session; the cookie holds the token, the table only its SHA-256."""

    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    address: Mapped[str] = mapped_column(ForeignKey("users.address"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
