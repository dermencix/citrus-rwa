"""Response/request models. SIM-wei amounts are decimal strings (JS numbers lose precision past 2^53);
grams are plain integers. Addresses are lowercase hex."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

UINT32_MAX = 2**32 - 1
UINT64_MAX = 2**64 - 1
UINT256_MAX = 2**256 - 1

Wei = str


class ProblemOut(BaseModel):
    message: str
    fatal: bool


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    problems: list[ProblemOut] = []


class ClockOut(BaseModel):
    day: int
    date: date | None


ActorKind = Literal["market_maker", "bot"]


def actor_kind(value: str | None) -> ActorKind | None:
    """The stored `actors.kind` as the API's literal (anything else is no kind)."""
    return "market_maker" if value == "market_maker" else "bot" if value == "bot" else None


class ActorOut(BaseModel):
    key: str
    label: str
    hint: str
    address: str
    kind: ActorKind | None  # M8.6: a simulation bot, or None (a person or a role)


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
    service_fees_paid: Wei  # SIM moved from tree owners to producers as service fees (M11)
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
    # True: the feed report behind it was written by the oracle admin over the deviation limit;
    # False: signed by the feeder; None: not from the feed (or from a feed not indexed here).
    ref_admin_override: bool | None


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
    # The same chain state every response carries as headers (`citrus.api.chain_state`): read
    # models reflect every block up to and including `as_of_block`.
    as_of_block: int | None
    as_of_block_hash: str | None
    sync_status: Literal["synced", "projecting", "empty"]
    deployment_id: str | None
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
    market_source: str | None = None  # the Hal series behind the crop's real prices (M5 scenarios)
    market_note: str | None = None  # why that series stands for the crop, from the scenario


class TreeSeasonOut(BaseModel):
    season_id: int
    tree_id: int
    beneficiary: str
    planned: bool
    harvest_day: int | None
    latest_report_id: int | None
    # Service fee (M11, ADR-0013): "0" for a harvest share or the producer's own tree.
    fee_wei: Wei
    fee_due_wei: Wei  # still owed (CitrusSeasonManager.feeDue): payable while Locked until the deadline
    fee_paid: bool
    fee_payer: str | None
    forfeited_grams: int | None  # the beneficiary share that went to the producer (unpaid fee)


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
    day: int = Field(ge=0, le=UINT32_MAX)  # SimClock day (uint32)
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


AgreementKind = Literal["HarvestShare", "FixedFee", "Hybrid"]


class AgreementOut(BaseModel):
    kind: AgreementKind
    beneficiary_share_bps: int
    fixed_fee_wei: Wei  # per tree and season; "0" for a harvest share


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
    forfeited_grams: int | None  # M11: share forfeited to the producer (fee unpaid); None: kept
    reject_reason_hash: str | None
    evidence: dict[str, Any] | None


class ServiceFeeTreeOut(BaseModel):
    tree_id: int
    fee_due_wei: Wei
    fee_payer: str | None
    forfeited_grams: int | None


class ServiceFeeSeasonOut(BaseModel):
    """An account's fee-bearing trees in one fixed-fee or hybrid season (M11.2, ADR-0013)."""

    season_id: int
    label: str
    state: str
    producer: str
    plan_deadline_day: int
    fee_wei: Wei  # per tree
    payable: bool  # Locked and today <= plan_deadline_day
    days_left: int | None  # days after today the fee can still be paid; None when not payable
    due_wei: Wei
    paid_wei: Wei
    trees: list[ServiceFeeTreeOut]


class EvidenceIn(BaseModel):
    season_id: int = Field(ge=0, le=UINT256_MAX)
    tree_id: int = Field(ge=0, le=UINT256_MAX)
    grams: int = Field(ge=0, le=UINT64_MAX)  # report grams are uint64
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


class HistoryLinksOut(BaseModel):
    """Objects an event points to."""

    tree_id: int | None
    season_id: int | None
    lot_id: int | None
    report_id: int | None
    listing_id: int | None


class HistoryEntryOut(BaseModel):
    """One chain event in a tree's or lot's history (`api/history.py`)."""

    block_number: int
    log_index: int
    tx_hash: str
    tx_from: str
    # Simulation day the event happened on.
    day: int
    contract: str
    event: str
    links: HistoryLinksOut
    # Decoded event arguments as stored: uints as decimal strings, addresses lowercase hex.
    args: dict[str, Any]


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


class ListingRightsOut(BaseModel):
    """Tree listings: which season rights a buyer gets now (§4.4)."""

    snapshot_count: int  # pass to `buy`; a snapshot starting first makes the purchase revert
    included: list[str]  # Open seasons of the crop (snapshot not started): the right goes with the tree
    kept_by_seller: list[str]  # snapshot started, season not finalized: the right stays with the seller
    frozen: bool  # a snapshot is running: the tree cannot be bought right now


class ListingOut(BaseModel):
    listing_id: int
    seller: str
    asset_type: str
    token_id: int
    remaining: int
    price_per_unit: Wei
    active: bool
    alive: bool  # false once expired, epoch-cancelled or (tree) moved: never buyable again
    # buyable: a purchase would go through now; stale: alive but not buyable now (seller lacks the
    # token or approval, lot expired); dead: active on chain, never buyable again; closed: filled
    # or cancelled. `active` alone says only the on-chain record is open.
    status: Literal["buyable", "stale", "dead", "closed"]
    valid_until_day: int | None  # last day it can be bought; None = no expiry
    fillable_amount: int
    rights: ListingRightsOut | None = None  # trees only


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
    admin_override: bool  # written by the oracle admin over the deviation limit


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


# ---------------------------------------------------------------------------- price forecasts (M6.1)


class MlMetricOut(BaseModel):
    family: str  # naive_last | naive_seasonal | naive_last_year | ridge | catboost | catboost_raw
    horizon: int  # weeks
    period: str  # warmup | validation | test | holdout | a single origin year ("2025")
    crop: str  # crop code or ALL
    n: int
    mae: float  # base-month TL/kg
    mape: float  # %
    skill: float | None  # 1 - MAE / MAE(naive_last) on the same rows
    coverage80: float
    coverage90: float
    width80: float  # % of the origin price
    pinball: float


class MlEvaluationOut(BaseModel):
    id: int
    created_at: datetime
    data_hash: str
    selected: dict[str, str]  # horizon (weeks) -> family
    periods: dict[str, list[int]]  # name -> [first year, last year]
    cutoffs: list[str]
    metrics: list[MlMetricOut]


class ForecastPointOut(BaseModel):
    horizon: int  # weeks
    family: str
    cutoff: date  # the model was trained on weeks complete by this day
    target_day: int  # scenario day of the target week's midpoint
    q05: Wei  # grade-B reference price quantiles, SIM-wei per gram
    q10: Wei
    q50: Wei
    q90: Wei
    q95: Wei


class ForecastOut(BaseModel):
    crop_id: int
    day: int
    available: bool
    # no_evaluation | synthetic_prices | no_price | off_season | no_forecast
    reason: str | None = None
    real_date: date | None = None
    origin_week: date | None = None  # the last complete week the forecast starts from
    origin_day: int | None = None
    origin_price_per_gram: Wei | None = None
    points: list[ForecastPointOut] = Field(default_factory=list)


class RiskDayOut(BaseModel):
    """Expected harvest risk of one window day (M6.2, ADR-0005): climatology, not a forecast."""

    day: int
    survival: float  # expected share of the season's fruit still on the tree
    p_a: float  # expected grade mix of a harvest on this day
    p_b: float
    p_c: float
    p_rain: float  # share of past years in which rain blocked harvest on this day
    p_frost: float  # ... with a damaging frost night
    p_crack: float  # ... with a cracking event


class SeasonRiskOut(BaseModel):
    season_id: int
    enabled: bool
    reason: str | None = None  # off: the scenario has no harvest_risk for this crop
    label: Literal["unvalidated_rule_model"]
    profile: str | None = None
    reference_from: int | None = None  # marketing years averaged
    reference_to: int | None = None
    days: list[RiskDayOut] = Field(default_factory=list)


class PlanDayOut(BaseModel):
    """One window day of the harvest recommendation (M6.4, ADR-0007). Values are SIM per kg of
    expected harvest (floats: model outputs, not chain amounts)."""

    day: int
    mean: float  # E[R]
    tail90: float  # mean revenue of the worst 10% of scenarios
    tail95: float
    p_loss: float  # P(more than 10% of the fruit lost)
    price_b: float  # E[grade-B price]
    survival: float  # E[share of the fruit left at the actual pick]
    quality: float  # E[grade price factor vs grade B]
    p_rain: float  # P(rain moves the pick to a later day)


class PlanShareOut(BaseModel):
    day: int
    share: float  # share of the trees on the day


class PlanValueOut(BaseModel):
    day: int
    value: float  # SIM per expected kg


class PlanSplitOut(BaseModel):
    lam: float
    days: list[PlanShareOut]  # shares sum to 1
    mean: float
    tail: float


class PlanModelOut(BaseModel):
    version: str
    input_hash: str
    scenarios: int
    weather_from: int | None
    weather_to: int | None
    price_years: list[int]
    alpha: float


class PlanTrackOut(BaseModel):
    """Recommendation vs what happened, once the season is finalized (SIM per expected kg)."""

    splits: dict[str, float]  # lambda -> realized value of that split
    chosen_all: float | None  # mean over the season's trees of their actual harvest day
    chosen_mine: float | None  # the same for `account`'s trees
    earliest: float  # first window day
    best: float  # best single day in hindsight
    best_day: int
    days: list[PlanValueOut]  # realized value per window day


class SeasonPlanOut(BaseModel):
    season_id: int
    enabled: bool
    reason: str | None = None  # off: no recommendation; not_yet: the season has not opened
    label: Literal["decision_support"]
    source: str | None = None  # simulate | demo
    as_of_day: int | None = None
    as_of_date: date | None = None
    model: PlanModelOut | None = None
    days: list[PlanDayOut] = Field(default_factory=list)
    splits: list[PlanSplitOut] = Field(default_factory=list)
    tracking: PlanTrackOut | None = None


class WeekRiskOut(BaseModel):
    week: int  # 0 = the week starting 1 September
    start: date  # that week in the marketing year being played
    p_frost: float  # share of years with a night <= 0 degC in the week (reanalysis grid)
    p_hard_frost: float  # <= -2 degC
    rain_day_share: float  # share of days with >= 2 mm
    p_heat: float  # share of years with a day >= 35 degC


class RiskCalendarOut(BaseModel):
    location: str
    available: bool
    reason: str | None = None  # synthetic_weather | no_weather
    played_year: int | None = None  # real marketing year the scenario replays today
    today_week: int | None = None  # the week (0 = from 1 September) today's real date falls in
    reference_from: int | None = None
    reference_to: int | None = None
    weeks: list[WeekRiskOut] = Field(default_factory=list)


class ValuationBasisOut(BaseModel):
    crop_id: int
    as_of_day: int
    as_of_date: date | None
    marketing_year: int  # season whose scenarios set the value per kg
    model_version: str
    input_hash: str
    scenarios: int
    price_years: list[int]
    value_per_kg: float  # E[SIM per expected kg], lambda = 0 split
    tail_per_kg: float  # worst-10% mean of the same split


class RateValueOut(BaseModel):
    rate: float
    value: Wei


class TreeValueOut(BaseModel):
    tree_id: int
    crop_id: int
    basis_day: int
    value: Wei  # present value at the scenario's discount rate
    values: list[RateValueOut]  # the same at the sensitivity rates
    first_year: int | None  # first marketing year a buyer today would get
    seasons: int  # cash flows counted
    listing_price: Wei | None  # cheapest active tree listing
    last_trade_price: Wei | None


class TreeValuesOut(BaseModel):
    enabled: bool
    reason: str | None = None  # off: the scenario has no valuation
    label: Literal["decision_support"]
    today: int
    discount_rate: float | None = None
    max_age: int | None = None
    rates: list[float] = Field(default_factory=list)
    bases: list[ValuationBasisOut] = Field(default_factory=list)
    trees: list[TreeValueOut] = Field(default_factory=list)


class ValueFlowOut(BaseModel):
    marketing_year: int
    day: int  # SimClock day the cash is expected (middle of the harvest window)
    grams: int  # the tree's expected harvest
    net: Wei  # beneficiary's expected share
    fee: Wei  # M11: the season's service fee for the tree, "0" for a harvest share
    fee_day: int | None  # when the fee is due (the plan deadline); None without a fee
    discount: float
    present: Wei  # share discounted from `day` minus the fee discounted from `fee_day`; can be < 0
    included: bool  # false: the season's right is already fixed (snapshot) or its day has passed


class TreeValueDetailOut(BaseModel):
    enabled: bool
    reason: str | None = None
    label: Literal["decision_support"]
    today: int
    discount_rate: float | None = None
    max_age: int | None = None
    basis: ValuationBasisOut | None = None
    tree: TreeValueOut | None = None
    flows: list[ValueFlowOut] = Field(default_factory=list)


# ---------------------------------------------------------------- spot exchange (M7.4, ADR-0009)


class SpotOrderIn(BaseModel):
    """An EIP-712 `Order` as the trader signed it (camelCase, wide integers as decimal strings)."""

    trader: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")
    side: int = Field(ge=0, le=255)
    lotId: str = Field(pattern=r"^\d{1,78}$")
    amount: str = Field(pattern=r"^\d{1,78}$")
    pricePerGram: str = Field(pattern=r"^\d{1,78}$")
    validUntilDay: int = Field(ge=0, le=UINT32_MAX)
    epoch: str = Field(pattern=r"^\d{1,20}$")
    salt: str = Field(pattern=r"^\d{1,78}$")
    postOnly: bool


class PlaceSpotOrderIn(BaseModel):
    order: SpotOrderIn
    signature: str = Field(pattern=r"^0x[0-9a-fA-F]{130}$")


class PlacedSpotOrderOut(BaseModel):
    order_hash: str
    seq: int
    # The engine's events for this order (accepted, fills, rested, ...), as the engine sends them.
    events: list[dict[str, Any]]


class SpotOrderOut(BaseModel):
    order_hash: str
    status: Literal["open", "partially_filled", "filled", "cancelled", "expired", "stale"]
    seq: int
    filled: int  # grams matched in the engine
    remaining: int
    trader: str
    side: int
    lot_id: int
    amount: int
    price_per_gram: Wei
    valid_until_day: int
    post_only: bool
    # The rest of the signed struct, so a wallet can cancel the order on chain (`cancel(Order)`).
    epoch: str
    salt: str
    # What the chain says (spot_order_states): grams settled, cancelled on chain.
    settled: int
    cancelled_on_chain: bool


class SpotLevelOut(BaseModel):
    price_per_gram: Wei
    grams: int
    orders: int
    mm_grams: int  # M8.6: of `grams`, the market maker's (a simulation bot); 0 without one


class SpotBookOut(BaseModel):
    lot_id: int
    open: bool
    expiry_day: int
    day: int
    last_seq: int
    bids: list[SpotLevelOut]
    asks: list[SpotLevelOut]


class ExchangeFeeOut(BaseModel):
    fee_bps: int  # the taker fee in basis points; the maker pays none
    # chain: the projected FeeSet; config: the setting, on a deployment that never emitted one
    source: Literal["chain", "config"]


class SpotFillOut(BaseModel):
    fill_id: int
    lot_id: int
    maker_hash: str
    taker_hash: str
    maker_side: int
    buyer: str
    seller: str
    amount: int
    price_per_gram: Wei
    fee_preview: Wei
    status: Literal["matched", "sending", "settled", "busted"]
    tx_hash: str | None
    error_name: str | None
    culprit: str | None
    # Still counts against the trader's balance (the order checks' rule): not settled, or settled in
    # a block the indexer has not projected yet.
    committed: bool


# ---------------------------------------------------------------------------- market quality (M7.6.3)

Measure = float | None


class MarketQualityOut(BaseModel):
    """The measures of a product or a lot (citrus.exchange.metrics.measures.Quality). Shares are
    0..1, spreads and costs bps, depth kg, times in the tape's unit; None where undefined."""

    observed: float
    two_sided_share: Measure
    one_sided_share: Measure
    empty_share: Measure
    spread_bps: dict[str, Measure]  # mean, median, p90
    depth_best_kg: dict[str, Measure]  # bid, ask
    depth_band_kg: dict[str, dict[str, Measure]]  # band (bps) -> bid, ask
    cost_bps: dict[str, dict[str, Measure]]  # size (kg) -> buy, sell, round_trip, fillable_share
    trades: int
    volume_kg: float
    volume_sim: float
    effective_spread_bps: Measure
    quoted_trades: int
    realized: dict[str, dict[str, Measure]]  # horizon -> realized_bps, impact_bps, effective_bps, n
    slippage_bps: dict[str, Measure]  # vs_mid, vs_best, vs_ref
    fill_ratio: Measure
    taker_orders: int
    price_vs_ref_bps: Measure
    amihud: Measure
    maker_share: dict[str, float]
    taker_share: dict[str, float]
    participant_presence: Measure
    participant_obligation: Measure  # §19: presence with the minimum size (10 kg) each side
    participant_at_best: Measure
    latency: dict[str, dict[str, Measure]]  # stage -> p50, p95, max, n
    busted_share: Measure
    unsettled: int


class ProductQualityOut(MarketQualityOut):
    crop_id: int
    grade: int


class LotQualityOut(MarketQualityOut):
    lot_id: int


class ExchangeMetricsOut(BaseModel):
    unit: Literal["second", "event", "round"]  # event: rows without a clock in the window
    window: list[float]  # start and end, in the unit
    since_day: int | None
    today: int
    horizons: list[float]
    participant: str | None  # the market maker whose presence is measured
    orders: dict[str, int]  # placed, cancelled, rejected
    products: list[ProductQualityOut]
    lots: list[LotQualityOut]


# ---------------------------------------------------------------------------- M8.1 market data


Interval = Literal["day", "week", "month"]


class CandleOut(BaseModel):
    """One period's OHLCV (citrus.exchange.marketdata.Candle): sim calendar, prices in wei/g."""

    day: int  # the period's first sim day
    date: str | None  # its calendar date (ISO), when the scenario has a start date
    open: Wei
    high: Wei
    low: Wei
    close: Wei
    vwap: Wei  # notional / volume, rounded down
    volume: int  # grams
    notional: Wei
    trades: int
    lots: int  # lots that traded in the period
    pending: int  # trades matched but not settled on chain yet


class CandlesOut(BaseModel):
    interval: Interval
    today: int
    lot_id: int | None  # the lot, or None for a product
    crop_id: int | None
    grade: int | None
    marketing_year: int | None  # None: every year (or the lot's year is unknown)
    candles: list[CandleOut]  # only periods with a trade, oldest first


class SpotTradeOut(BaseModel):
    """A match of the engine (busted ones are left out), in engine order."""

    fill_id: int
    lot_id: int
    crop_id: int
    grade: int
    marketing_year: int | None
    day: int
    date: str | None
    seq: int  # the engine log row: the order within a day
    price_per_gram: Wei
    amount: int
    taker_side: Literal[0, 1]  # 0 = the taker bought
    buyer: str
    seller: str
    buyer_label: str | None  # the actor's label (scenario accounts, bots)
    seller_label: str | None
    buyer_kind: ActorKind | None  # M8.6: a simulation bot ("bot", "market_maker") or None
    seller_kind: ActorKind | None
    status: Literal["settled", "pending"]


class ProductIndexOut(BaseModel):
    """The product index (ADR-0012): per period, the VWAP of all the product's lots."""

    crop_id: int
    grade: int
    marketing_year: int | None
    points: list[CandleOut]


class ExchangeIndexOut(BaseModel):
    interval: Interval
    today: int
    products: list[ProductIndexOut]


# ---------------------------------------------------------------------------- M8.5 positions


class PositionOut(BaseModel):
    """One lot of an account (citrus.exchange.positions): average cost; SIM-wei as strings (the
    realized result may be negative)."""

    lot_id: int
    crop_id: int
    grade: int
    lot_status: str
    held: int  # grams
    cost: Wei  # of what is held
    cost_known: bool  # False when something came in without a Hal price to value it
    avg_cost_per_gram: Wei | None
    realized: Wei  # sales' proceeds − their cost
    proceeds: Wei
    disposed_cost: Wei  # cost taken away by consumption and transfers out (no result)
    acquired: dict[str, int]  # claim | spot_buy | market_buy | transfer_in -> grams
    disposed: dict[str, int]  # spot_sell | market_sell | hal_sale | consumed | transfer_out -> grams
    hal_value: Wei | None  # what the Hal would pay for the held grams at today's reference; 0 once expired
    unrealized_hal: Wei | None
    bid_value: Wei | None  # what the book's bids would pay now (None: no book or no engine)
    bid_grams: int | None  # of the held grams the bids would take
    unrealized_bid: Wei | None  # on those grams


class PendingFillOut(BaseModel):
    fill_id: int
    lot_id: int
    side: Literal["buy", "sell"]
    amount: int
    price_per_gram: Wei
    status: str  # matched | sending


class PositionTotalsOut(BaseModel):
    cost: Wei
    realized: Wei
    hal_value: Wei | None  # None when a held lot has no Hal price
    unrealized_hal: Wei | None


class PositionsOut(BaseModel):
    address: str
    today: int
    positions: list[PositionOut]  # held or traded lots, by lot id
    totals: PositionTotalsOut
    pending: list[PendingFillOut]  # matched in the engine, not settled on chain yet


# ---------------------------------------------------------------------------- M8.6 what the bots see


class BotSignalOut(BaseModel):
    """One trader preset's view of the lot before its noise (`heterogeneous.expectation`)."""

    strategy: Literal["fundamentalist", "chartist", "informed"]
    fundamental: Wei  # F: the reference, or the forecast applied to it (informed)
    trend_bps_per_day: float  # the chartist's trend (every preset computes it; only weights differ)
    fundamental_bps: float  # w_f·(F − p)/p / Σw, in bps
    chartist_bps: float  # w_c·trend·h / Σw, in bps
    signal_bps: float  # their sum: the expected change without the noise
    min_edge_bps: int  # no order below this
    direction: Literal["buy", "sell", "none"]  # by the signal alone; the noise can change it


class MarketMakerViewOut(BaseModel):
    """The market maker's quoting centre and its preset spreads; the inventory skew and the Hal floor
    it applies are not shown."""

    anchor: Wei
    half_spread_bps: int
    level_step_bps: int
    levels: int


class BotSignalsOut(BaseModel):
    lot_id: int
    day: int
    available: bool
    reason: Literal["no_anchor", "lot_closed"] | None = None
    anchor: Wei | None = None  # the reference price
    anchor_source: Literal["hal", "feed"] | None = None
    mid: Wei | None = None  # p: what the traders compare with
    mid_source: Literal["book", "trade", "anchor"] | None = None
    engine_up: bool  # without the engine the bots see no book either
    book_open: bool  # the bots place orders only on a lot whose book is open
    trades_seen: int  # the lot's settled trades the bots count (recent ones)
    history_days: int  # days with a reference report inside the chartist's window
    trend_window_days: int  # that window (the chartist preset's `trend_days`)
    forecast_bps: int | None = None  # the M6.1 change the informed preset applies
    strategies: list[BotSignalOut] = []
    market_maker: MarketMakerViewOut | None = None
    # Honesty: a simulation, the presets' parameters (a scenario's bots may differ), and what is
    # random per bot and round, so not shown.
    label: Literal["simulation"] = "simulation"
    params: Literal["presets"] = "presets"
    excluded: list[str] = ["noise", "margin", "order_size", "lot_choice"]
