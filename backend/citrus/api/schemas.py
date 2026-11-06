"""Response/request models. SIM-wei amounts are decimal strings (JS numbers lose precision past 2^53);
grams are plain integers. Addresses are lowercase hex."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Wei = str


class ClockOut(BaseModel):
    day: int
    date: date | None


class ActorOut(BaseModel):
    key: str
    label: str
    hint: str
    address: str


class ConfigOut(BaseModel):
    chain_id: int
    rpc_url: str
    contracts: dict[str, str]
    siwe_domain: str
    siwe_uri: str
    # Named local simulation accounts (scenario). Empty outside a seeded local setup.
    actors: list[ActorOut]


class CheckOut(BaseModel):
    name: str
    ok: bool
    detail: str


class MoneySupplyOut(BaseModel):
    total_minted: Wei
    total_held: Wei
    minted_by_reason: dict[str, Wei]
    held_by_group: dict[str, Wei]
    checks: list[CheckOut]


class StockRowOut(BaseModel):
    approved: int
    claimed: int
    claimable: int
    lost: int
    circulating: int
    consumed: int
    wasted: int


class CropStockOut(BaseModel):
    crop_id: int
    stock: StockRowOut


class StockOut(BaseModel):
    total: StockRowOut
    by_crop: list[CropStockOut]
    checks: list[CheckOut]


class PricePointOut(BaseModel):
    day: int
    price_per_gram: Wei
    source: str  # sim:<scenario> | halgov | model-fill


class PriceSeriesOut(BaseModel):
    crop_id: int
    grade: int
    points: list[PricePointOut]


class HalDayOut(BaseModel):
    day: int
    crop_id: int
    grams: int
    total_price: Wei


class PricesOut(BaseModel):
    series: list[PriceSeriesOut]
    hal_daily: list[HalDayOut]


class HalProductOut(BaseModel):
    crop_id: int
    grade: int
    ref_price_per_gram: Wei
    daily_limit_grams: int
    slope_bps: int
    bought_today: int
    ref_source_day: int | None  # feed day behind the reference, if synced from the feed
    ref_source_hash: str | None


class HalPurchaseOut(BaseModel):
    seller: str
    lot_id: int
    crop_id: int
    grade: int
    day: int
    grams: int
    total_price: Wei
    block_number: int


class IndexerStatusOut(BaseModel):
    chain_id: int
    head_block: int | None
    last_ingested_block: int | None
    projected_block: int
    projected_log_index: int
    # Read models reflect every block up to and including this one.
    synced_block: int | None
    lag_blocks: int | None


class SimMintOut(BaseModel):
    block_number: int
    to: str
    amount: Wei
    reason: str


class SimSupplyOut(BaseModel):
    total_supply: Wei
    mints: list[SimMintOut]


class CropOut(BaseModel):
    crop_id: int
    code: str
    name: str
    variety: str


class TreeSeasonOut(BaseModel):
    season_id: int
    tree_id: int
    beneficiary: str
    planned: bool
    harvest_day: int | None
    latest_report_id: int | None


class TreeOut(BaseModel):
    tree_id: int
    label: str
    crop: CropOut | None
    orchard_id: int | None
    planting_year: int | None
    expected_yield_kg: int | None
    owner: str | None
    transfers_frozen: bool
    seasons: list[TreeSeasonOut]


OperationType = Literal["irrigation", "fertilization", "spraying", "pruning", "inspection", "other"]


class FarmOperationIn(BaseModel):
    day: int = Field(ge=0)
    operation_type: OperationType
    quantity: str | None = Field(default=None, max_length=80)
    cost_wei: Wei = Field(default="0", pattern=r"^\d{1,78}$")
    notes: str | None = Field(default=None, max_length=2_000)
    evidence_ref: str | None = Field(default=None, max_length=200)


class FarmOperationOut(BaseModel):
    id: int
    tree_id: int
    day: int
    operation_type: str
    quantity: str | None
    cost_wei: Wei
    notes: str | None
    evidence_ref: str | None
    created_by: str
    created_at: datetime


class AgreementOut(BaseModel):
    kind: str
    beneficiary_share_bps: int
    fixed_fee_wei: Wei


class SeasonOut(BaseModel):
    season_id: int
    label: str
    crop_id: int
    marketing_year: int
    location_id: int
    producer: str
    window_start_day: int
    window_end_day: int
    plan_deadline_day: int
    daily_capacity: int
    shelf_life_days: int
    storage_class: int
    state: str
    tree_count: int
    snapshotted: int
    planned: int
    approved: int
    agreement: AgreementOut | None


class CapacityDayOut(BaseModel):
    day: int
    planned: int
    capacity: int


class ReportOut(BaseModel):
    report_id: int
    season_id: int
    tree_id: int
    grams: int
    grade: int
    report_hash: str
    submitter: str
    status: str
    auditor: str | None
    lot_id: int | None
    beneficiary_grams: int | None
    producer_grams: int | None
    reject_reason_hash: str | None
    evidence: dict[str, Any] | None


class EvidenceIn(BaseModel):
    season_id: int
    tree_id: int
    grams: int = Field(ge=0)
    grade: int = Field(ge=1, le=255)
    document: dict[str, Any]


class EvidenceOut(BaseModel):
    report_hash: str


class LotOut(BaseModel):
    lot_id: int
    lot_key: str
    crop_id: int
    grade: int
    location_id: int
    harvest_week: int
    storage_class: int
    expiry_day: int
    status: str
    total_supply: int
    approved_grams: int
    claimed_grams: int


class ProvenanceOut(BaseModel):
    report_id: int
    season_id: int
    tree_id: int
    grams: int


class HolderOut(BaseModel):
    account: str
    balance: int


class LotDetailOut(LotOut):
    provenance: list[ProvenanceOut]
    holders: list[HolderOut]


class ListingOut(BaseModel):
    listing_id: int
    seller: str
    asset_type: str
    token_id: int
    remaining: int
    price_per_unit: Wei
    active: bool
    fillable_amount: int


class TradeOut(BaseModel):
    listing_id: int
    buyer: str
    seller: str
    amount: int
    total_price: Wei
    fee: Wei
    block_number: int
    tx_hash: str


class LotHoldingOut(BaseModel):
    lot_id: int
    balance: int
    status: str


class ClaimableOut(BaseModel):
    lot_id: int
    claimable: int


class PortfolioOut(BaseModel):
    address: str
    sim_balance: Wei
    trees: list[int]
    lots: list[LotHoldingOut]
    claimables: list[ClaimableOut]
    beneficiary_of: list[TreeSeasonOut]
    listings: list[ListingOut]


class NonceOut(BaseModel):
    nonce: str
    expires_at: datetime
    domain: str
    uri: str
    chain_id: int


class SignInIn(BaseModel):
    message: str = Field(max_length=4_000)
    signature: str = Field(pattern=r"^0x[0-9a-fA-F]{130}$")


class RoleOut(BaseModel):
    contract: str
    role: str


class MeOut(BaseModel):
    address: str
    roles: list[RoleOut]


class DataSourceOut(BaseModel):
    source: str
    files: int
    failed_files: int
    rows: int
    first_day: date | None
    last_day: date | None
    days_with_data: int
    longest_gap_days: int
    issues: dict[str, int]


class DataIssueCountOut(BaseModel):
    source: str
    rule: str
    severity: str
    count: int


class DataSourcesOut(BaseModel):
    sources: list[DataSourceOut]
    issues: list[DataIssueCountOut]
    attributions: list[str]


class FeedLatestOut(BaseModel):
    crop_id: int
    grade: int
    day: int
    price_per_gram: Wei
    source_hash: str
    fresh: bool
    evidence_kind: str | None  # halgov | model-fill | sim:<scenario> | manual
    evidence_week: str | None


class FeedReportOut(BaseModel):
    block_number: int
    crop_id: int
    grade: int
    day: int
    price_per_gram: Wei
    source_hash: str
    signer: str
    admin_override: bool


class FeedOut(BaseModel):
    today: int
    hal_feed: str | None
    heartbeat_days: int | None
    max_deviation_bps: int | None
    latest: list[FeedLatestOut]
    recent: list[FeedReportOut]
