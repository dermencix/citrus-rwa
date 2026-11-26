"""Scenario format (scenarios/kumluca-100.yaml): typed models, loader, tree expansion and hash.
M5 adds real-data sources (`prices`, `weather`, per-crop `market_series`; ADR-0003).

Pure: no web3 or database imports, so the simulation runner and tests can use it anywhere.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from enum import IntEnum
from pathlib import Path
from typing import Any, Literal

import yaml
from numpy.random import PCG64, Generator, SeedSequence
from pydantic import BaseModel, ConfigDict, Field, model_validator

from citrus.data.specs import MarketSeriesSpec, PriceSourceSpec, WeatherSourceSpec
from citrus.risk.params import PROFILES, RiskParams, profile

WEI_PER_SIM = 10**18
GRAMS_PER_KG = 1000
BPS = 10_000
ADDRESS = r"^0x[0-9a-fA-F]{40}$"

# Independent random streams, so adding draws to one never shifts another (see `make_rng`).
STREAM_TREES = 1
STREAM_WEATHER = 2
STREAM_YIELD = 3
STREAM_GRADE = 4
STREAM_PRICE = 5
STREAM_BEHAVIOR = 6
STREAM_HAL_ORDER = 7  # daily seller order at the Hal (`hal.sale_order: shuffled`)
STREAM_EXCHANGE = 8  # (account index): order salts on the exchange (M7.6.4)
# Behaviour decisions under `behavior.draws: keyed`: each one has its own sub-stream of STREAM_BEHAVIOR,
# keyed by what it decides about, so a change in event order never shifts another decision's draw.
DRAW_TREE_ORDER = 1  # order the producer lists the trees in
DRAW_TREE_BUY = 2  # (tree)
DRAW_NO_PLAN = 3  # (crop, marketing year, tree)
DRAW_REPORT_REJECTED = 4  # (crop, marketing year, tree)
DRAW_NO_CLAIM = 5  # (actor index, crop, grade, location, harvest week, storage class)


class Grade(IntEnum):
    A = 1
    B = 2
    C = 3


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReferencePriceSpec(_Model):
    base_sim_per_kg: int = Field(gt=0)
    seasonal_amplitude: float = Field(ge=0, lt=1)
    daily_volatility: float = Field(ge=0, lt=1)
    mean_reversion: float = Field(default=0.95, ge=0, lt=1)

    @property
    def base_wei_per_gram(self) -> int:
        return self.base_sim_per_kg * WEI_PER_SIM // GRAMS_PER_KG


class CropSpecV2(_Model):
    id: int = Field(gt=0)
    code: str
    name: str
    variety: str
    tree_count: int = Field(gt=0)
    expected_yield_kg: int = Field(gt=0)
    planting_year_range: tuple[int, int]
    list_price_sim: int = Field(gt=0)
    harvest_window: tuple[int, int]  # days from 1 Sep of the marketing year, inclusive
    plan_deadline_offset: int = Field(gt=0)
    daily_capacity: int = Field(gt=0)
    shelf_life_days: int = Field(gt=0)
    storage_class: int = Field(ge=0, le=255)
    alternate_bearing: bool = False
    weather_sigma: float = Field(default=0.1, gt=0)
    reference_price: ReferencePriceSpec
    market_series: MarketSeriesSpec | None = None  # real price rows for this crop (M5)
    # Why `market_series` stands for this crop when it is not the crop's own series (e.g. a variety
    # priced with its product's national average). Shown with the prices; display only, so it is
    # left out of `scenario_hash`.
    market_note: str | None = None

    @model_validator(mode="after")
    def _check(self) -> CropSpecV2:
        lo, hi = self.planting_year_range
        if lo > hi:
            raise ValueError(f"{self.code}: planting_year_range is empty")
        start, end = self.harvest_window
        if start > end:
            raise ValueError(f"{self.code}: harvest_window start > end")
        if self.window_days * self.daily_capacity < self.tree_count:
            raise ValueError(f"{self.code}: daily_capacity * window is smaller than tree_count")
        return self

    @property
    def window_days(self) -> int:
        return self.harvest_window[1] - self.harvest_window[0] + 1


class OrchardSpecV2(_Model):
    id: int
    name: str
    location_id: int
    region: str
    producer: str = Field(pattern=ADDRESS)


ActorKind = Literal["admin", "producer", "auditor", "treasury", "investor", "trader", "oracle"]
# Actor keys the simulation runner sends from, with their kind (`feeder` is optional, M5).
REQUIRED_ACTORS: dict[str, ActorKind] = {
    "admin": "admin",
    "producer": "producer",
    "auditor": "auditor",
    "buyer": "trader",
}


class ActorSpecV2(_Model):
    index: int = Field(ge=0)
    key: str
    kind: ActorKind
    label: str
    hint: str
    address: str = Field(pattern=ADDRESS)
    sim_genesis_sim: int = Field(default=0, ge=0)

    @property
    def sim_genesis_wei(self) -> int:
        return self.sim_genesis_sim * WEI_PER_SIM


class HalSpec(_Model):
    budget_sim: int = Field(gt=0)
    slope_bps: int = Field(ge=0, le=BPS)
    grade_factors_bps: dict[int, int]
    daily_limit_multiplier: float = Field(gt=0)
    # M6.3 (ADR-0006): the admin tops the Hal's balance up to this at the start of every marketing
    # year it buys in, with an explicit "hal budget" mint. None = one budget for the whole run.
    budget_per_marketing_year_sim: int | None = Field(default=None, gt=0)
    # In which order queued sellers reach the Hal each day; the first ones get the quota and the
    # better prices. None = "key" (by actor key, then lot: the M4 order, same hashes). "fifo": who
    # has waited longest first. "shuffled": a new seeded order every day.
    sale_order: Literal["key", "fifo", "shuffled"] | None = None

    @model_validator(mode="after")
    def _check(self) -> HalSpec:
        if set(self.grade_factors_bps) != {g.value for g in Grade}:
            raise ValueError("hal.grade_factors_bps must define grades 1, 2 and 3")
        if any(f <= 0 for f in self.grade_factors_bps.values()):
            raise ValueError("hal.grade_factors_bps must be positive")
        return self

    @property
    def budget_wei(self) -> int:
        return self.budget_sim * WEI_PER_SIM

    @property
    def yearly_budget_wei(self) -> int | None:
        s = self.budget_per_marketing_year_sim
        return None if s is None else s * WEI_PER_SIM


AGREEMENT_CODES = {"harvest_share": 1, "fixed_fee": 2, "hybrid": 3}  # CitrusSeasonManager.AgreementKind
MAX_FEE_WEI = 2**128 - 1  # CitrusSeasonManager.MAX_FEE_WEI


class AgreementSpec(_Model):
    """A producer agreement (design doc §4.6, ADR-0013). Validated like the contract's
    `_validateAgreement`: a harvest share has no fee; a fixed fee gives the whole harvest to the
    beneficiary; a hybrid splits it strictly. The fee is per tree and season, in whole SIM."""

    kind: Literal["harvest_share", "fixed_fee", "hybrid"]
    beneficiary_share_bps: int = Field(ge=0, le=BPS)
    fixed_fee_sim: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _contract_rule(self) -> AgreementSpec:
        fee, bps = self.fixed_fee_sim or 0, self.beneficiary_share_bps
        if self.kind == "harvest_share":
            if fee:
                raise ValueError("harvest_share has no fixed_fee_sim")
            return self
        if fee <= 0 or fee * WEI_PER_SIM > MAX_FEE_WEI:
            raise ValueError(f"{self.kind} needs 0 < fixed_fee_sim <= {MAX_FEE_WEI // WEI_PER_SIM}")
        if self.kind == "fixed_fee" and bps != BPS:
            raise ValueError("fixed_fee gives the whole harvest to the beneficiary (10000 bps)")
        if self.kind == "hybrid" and not 0 < bps < BPS:
            raise ValueError("hybrid needs 0 < beneficiary_share_bps < 10000")
        return self

    @property
    def kind_code(self) -> int:
        return AGREEMENT_CODES[self.kind]

    @property
    def fee_wei(self) -> int:
        return (self.fixed_fee_sim or 0) * WEI_PER_SIM


class SeasonSpecV2(_Model):
    crop: int
    marketing_year: int  # 2026 => "2026/27"
    agreement: AgreementSpec | None = None


class BehaviorSpec(_Model):
    no_plan_probability: float = Field(ge=0, le=1)
    report_rejected_probability: float = Field(ge=0, le=1)
    no_claim_probability: float = Field(ge=0, le=1)
    sell_to_hal_share: float = Field(ge=0, le=1)
    list_on_market_share: float = Field(ge=0, le=1)
    listing_markup: float = Field(gt=0)
    # How behaviour decisions draw their random numbers. `shared` (default, unset): one stream in
    # event order (M4; hashes unchanged). `keyed`: one draw per decision from `make_rng(seed,
    # STREAM_BEHAVIOR, DRAW_*, ...key)`, independent of the order events happen in.
    draws: Literal["shared", "keyed"] | None = None

    @model_validator(mode="after")
    def _check(self) -> BehaviorSpec:
        if self.sell_to_hal_share + self.list_on_market_share > 1:
            raise ValueError("behavior: sell_to_hal_share + list_on_market_share must be <= 1")
        return self


class HarvestRiskSpec(_Model):
    """M6.2 (ADR-0005): the harvest day changes what is harvested. `crops` maps a crop code to a risk
    profile (`citrus.risk.params.PROFILES`); crops not listed keep the day-independent model."""

    crops: dict[str, str]
    overrides: dict[str, dict[str, float]] = Field(default_factory=dict)
    rain_block_mm: float = Field(default=2.0, gt=0)

    @model_validator(mode="after")
    def _check(self) -> HarvestRiskSpec:
        for code, name in self.crops.items():
            if name not in PROFILES:
                raise ValueError(f"harvest_risk: {code} has unknown profile {name!r}")
            profile(name, self.overrides.get(code))  # raises on unknown parameters
        extra = set(self.overrides) - set(self.crops)
        if extra:
            raise ValueError(f"harvest_risk.overrides for crops without a profile: {sorted(extra)}")
        return self

    def params(self, code: str) -> RiskParams | None:
        name = self.crops.get(code)
        return None if name is None else profile(name, self.overrides.get(code))


class HarvestPolicySpec(_Model):
    """M6.3 (ADR-0006): how investors choose harvest days. `naive` is the M4-M6.2 rule (model price
    curve times expected harvest, tree by tree); `optimizer` splits each beneficiary's trees by
    E[R] - lam * CVaR_alpha(-R) over scenarios from real history (`citrus.plan`)."""

    kind: Literal["naive", "optimizer"] = "naive"
    lam: float = Field(default=0.5, ge=0)
    alpha: float = Field(default=0.9, ge=0, lt=1)


class ValuationSpec(_Model):
    """Tree valuation (design doc §11.3, ADR-0008): the present value of a tree's expected net
    harvest share. Off-chain only; it never changes what the simulation sends to the chain."""

    discount_rate: float = Field(default=0.08, gt=0, lt=1)  # real, per year (1 SIM = 1 real TL)
    max_age: int = Field(default=40, ge=1, le=100)  # last tree age with a cash flow


class ExchangeHoldersSpec(_Model):
    """Beneficiaries offer part of their Hal share on the exchange first (`traders/holder.py`)."""

    exchange_share: float = Field(default=0.4, ge=0, le=1)  # of the grams that would go to the Hal
    markup_bps: int = Field(default=300, ge=0, le=5_000)  # over the reference; never under the Hal
    offer_days: int = Field(default=5, ge=1, le=30)  # then what is left goes back to the Hal queue
    last_call: bool = True  # ... after selling what it can to the bids at or over the Hal's price


class ExchangeShockSpec(_Model):
    """From `day` on the reference price is the replayed one times (1 + bps); a shock of 0 ends the
    last. Written to the feed (the admin path when it jumps over the deviation limit)."""

    day: int = Field(ge=0)
    bps: int = Field(ge=-9_000, le=50_000)


class ExchangeSpec(_Model):
    """M7.6.4 (ADR-0009): the spot exchange inside `citrus simulate`, on the real engine. Absent =
    no exchange, the M4-M6 run and hashes unchanged."""

    rounds_per_day: int = Field(default=2, ge=1, le=24)
    # Marketing years the exchange trades in (None: every one): rounds cost time.
    marketing_years: list[int] | None = None
    bots: list[dict[str, Any]] = Field(default_factory=list)  # scenarios/bots/dev.yaml's format
    holders: ExchangeHoldersSpec | None = ExchangeHoldersSpec()
    shocks: list[ExchangeShockSpec] = Field(default_factory=list)

    def level_bps(self, day: int) -> int:
        level = 0
        for s in sorted(self.shocks, key=lambda x: x.day):
            if day >= s.day:
                level = s.bps
        return level


class ScenarioV2(_Model):
    name: str
    seed: int = Field(ge=0)
    start_date: date
    crops: list[CropSpecV2]
    orchard: OrchardSpecV2
    actors: list[ActorSpecV2]
    hal: HalSpec
    price_scenario: str
    price_scenarios: dict[str, float]
    default_agreement: AgreementSpec
    seasons: list[SeasonSpecV2]
    behavior: BehaviorSpec
    prices: PriceSourceSpec = PriceSourceSpec()
    weather: WeatherSourceSpec = WeatherSourceSpec()
    harvest_risk: HarvestRiskSpec | None = None  # M6.2; absent = M4/M5 behaviour, same hashes
    harvest_policy: HarvestPolicySpec | None = None  # M6.3; absent = naive, same hashes
    valuation: ValuationSpec | None = None  # §11.3 tree value; absent = none, same hashes
    exchange: ExchangeSpec | None = None  # M7.6.4; absent = no exchange, same hashes

    @model_validator(mode="after")
    def _check(self) -> ScenarioV2:
        crop_ids = [c.id for c in self.crops]
        if len(set(crop_ids)) != len(crop_ids):
            raise ValueError("duplicate crop id")
        if self.price_scenario not in self.price_scenarios:
            raise ValueError(f"price_scenario {self.price_scenario!r} is not in price_scenarios")
        if any(m <= 0 for m in self.price_scenarios.values()):
            raise ValueError("price_scenarios multipliers must be positive")
        for field in ("index", "key", "address"):
            values = [getattr(a, field) for a in self.actors]
            if len(set(values)) != len(values):
                raise ValueError(f"duplicate actor {field}")
        seen: set[tuple[int, int]] = set()
        for s in self.seasons:
            if (s.crop, s.marketing_year) in seen:
                raise ValueError(f"duplicate season crop={s.crop} marketing_year={s.marketing_year}")
            seen.add((s.crop, s.marketing_year))
            if s.crop not in crop_ids:
                raise ValueError(f"season refers to unknown crop {s.crop}")
            # Raises if the plan deadline would fall before day 1.
            season_schedule(self, s)
        if self.prices.mode != "model":
            missing = [c.code for c in self.crops if c.market_series is None]
            if missing:
                raise ValueError(f"prices.mode={self.prices.mode} needs market_series for {missing}")
            if self.prices.mode == "replay" and self.prices.replay_start is None:
                raise ValueError("prices.mode=replay needs prices.replay_start")
        if self.weather.mode == "replay" and not self.weather.years:
            raise ValueError("weather.mode=replay needs weather.years")
        if self.weather.mode == "dates" and self.prices.mode == "model":
            raise ValueError("weather.mode=dates needs real prices (prices.mode replay or bootstrap)")
        if self.harvest_risk is not None:
            if self.weather.mode != "dates":
                raise ValueError("harvest_risk needs weather.mode=dates")
            unknown = set(self.harvest_risk.crops) - {c.code for c in self.crops}
            if unknown:
                raise ValueError(f"harvest_risk: unknown crop code(s) {sorted(unknown)}")
        if self.policy.kind == "optimizer" and self.harvest_risk is None:
            raise ValueError("harvest_policy=optimizer needs harvest_risk (so real prices and weather)")
        if self.valuation is not None and self.harvest_risk is None:
            raise ValueError("valuation needs harvest_risk (its value per kg comes from the M6.3 scenarios)")
        self._check_actors()
        self._check_contract_ranges()
        return self

    def _check_actors(self) -> None:
        """The runner's fixed roles, and enough investors for what the scenario makes them do."""
        kinds = {a.key: a.kind for a in self.actors}
        for key, kind in REQUIRED_ACTORS.items():
            if kinds.get(key) != kind:
                raise ValueError(f"actors: needs {key!r} of kind {kind!r}")
        if "feeder" in kinds and kinds["feeder"] != "oracle":
            raise ValueError("actors: 'feeder' must be of kind 'oracle'")
        if self.orchard.producer.lower() != self.actor("producer").address.lower():
            raise ValueError("orchard.producer must be the address of the 'producer' actor")
        needed = 1
        if any(sum(s.crop == c.id for s in self.seasons) > 1 for c in self.crops):
            needed = 2  # resales before a later season's snapshot go from one investor to another
        if len(self.investors) < needed:
            raise ValueError(f"actors: needs at least {needed} investor(s), has {len(self.investors)}")

    def _check_contract_ranges(self) -> None:
        """Values the contracts store in fixed-size integers (SeasonConfig, lot expiry)."""

        def within(name: str, value: int, bits: int) -> None:
            if not 0 <= value < 2**bits:
                raise ValueError(f"{name} = {value} does not fit uint{bits}")

        within("orchard.location_id", self.orchard.location_id, 32)
        for c in self.crops:
            within(f"{c.code}: id", c.id, 16)
            within(f"{c.code}: daily_capacity", c.daily_capacity, 16)
            within(f"{c.code}: shelf_life_days", c.shelf_life_days, 32)
        for s in self.seasons:
            within(f"season {s.crop}/{s.marketing_year}: marketing_year", s.marketing_year, 16)
            sched = season_schedule(self, s)
            # The last lot of the season expires at the end of its harvest week plus shelf life.
            within(
                f"season {s.crop}/{s.marketing_year}: last lot expiry day",
                sched.window_end_day + 7 + sched.shelf_life_days,
                32,
            )

    @property
    def policy(self) -> HarvestPolicySpec:
        return self.harvest_policy or HarvestPolicySpec()

    def crop(self, crop_id: int) -> CropSpecV2:
        for c in self.crops:
            if c.id == crop_id:
                return c
        raise KeyError(f"unknown crop {crop_id}")

    def actor(self, key: str) -> ActorSpecV2:
        for a in self.actors:
            if a.key == key:
                return a
        raise KeyError(f"unknown actor {key}")

    @property
    def investors(self) -> list[ActorSpecV2]:
        return [a for a in self.actors if a.kind == "investor"]

    @property
    def price_multiplier(self) -> float:
        return self.price_scenarios[self.price_scenario]


@dataclass(frozen=True, slots=True)
class TreeSpec:
    tree_id: int
    orchard_id: int
    crop_id: int
    planting_year: int
    expected_yield_kg: int  # peak-age expectation for this tree
    bearing_phase: int | None  # 0/1 for alternate-bearing crops, None otherwise


@dataclass(frozen=True, slots=True)
class SeasonSchedule:
    """Absolute SimClock days and capacities of one crop season, ready for `SeasonConfig`."""

    crop_id: int
    marketing_year: int
    window_start_day: int
    window_end_day: int
    plan_deadline_day: int
    daily_capacity: int
    shelf_life_days: int
    storage_class: int
    beneficiary_share_bps: int
    agreement_kind: int = 1  # AGREEMENT_CODES
    fee_wei: int = 0  # per tree; > 0 only for fixed-fee and hybrid agreements (M11)


def load_scenario_v2(path: Path) -> ScenarioV2:
    return ScenarioV2.model_validate(load_scenario_data(path))


def load_scenario_data(path: Path, _seen: tuple[Path, ...] = ()) -> dict[str, Any]:
    """A scenario file's mapping. `extends: other.yaml` (relative to the file) starts from that
    scenario: the file's top-level keys replace the other's. The scenario hash is the merged one's,
    so a scenario that extends another never changes the other's hash."""
    path = path.resolve()
    if path in _seen:
        raise ValueError(f"{path.name}: extends itself")
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    parent = data.pop("extends", None)
    if parent is None:
        return data
    return {**load_scenario_data(path.parent / str(parent), (*_seen, path)), **data}


def make_rng(seed: int, *stream: int) -> Generator:
    """A `Generator(PCG64)` for one named stream of the scenario seed, e.g. `(STREAM_YIELD, crop, year)`."""
    return Generator(PCG64(SeedSequence([seed, *stream])))


def marketing_year_start_day(scenario: ScenarioV2, marketing_year: int) -> int:
    """SimClock day of 1 September of `marketing_year`."""
    return (date(marketing_year, 9, 1) - scenario.start_date).days


def marketing_year_of_day(scenario: ScenarioV2, day: int) -> tuple[int, int]:
    """(marketing year, day offset within it) for a SimClock day."""
    d = date.fromordinal(scenario.start_date.toordinal() + day)
    year = d.year if d.month >= 9 else d.year - 1
    return year, (d - date(year, 9, 1)).days


def season_schedule(scenario: ScenarioV2, season: SeasonSpecV2) -> SeasonSchedule:
    crop = scenario.crop(season.crop)
    base = marketing_year_start_day(scenario, season.marketing_year)
    start = base + crop.harvest_window[0]
    deadline = start - crop.plan_deadline_offset
    if deadline < 1:
        raise ValueError(f"{crop.code} {season.marketing_year}: plan deadline day {deadline} is before day 1")
    agreement = season.agreement or scenario.default_agreement
    return SeasonSchedule(
        crop_id=crop.id,
        marketing_year=season.marketing_year,
        window_start_day=start,
        window_end_day=base + crop.harvest_window[1],
        plan_deadline_day=deadline,
        daily_capacity=crop.daily_capacity,
        shelf_life_days=crop.shelf_life_days,
        storage_class=crop.storage_class,
        beneficiary_share_bps=agreement.beneficiary_share_bps,
        agreement_kind=agreement.kind_code,
        fee_wei=agreement.fee_wei,
    )


def plan_deadline_day(scenario: ScenarioV2, crop: CropSpecV2, marketing_year: int) -> int:
    """The last day beneficiaries plan and pay service fees, as in `season_schedule`."""
    start = marketing_year_start_day(scenario, marketing_year) + crop.harvest_window[0]
    return start - crop.plan_deadline_offset


def expand_trees(scenario: ScenarioV2) -> list[TreeSpec]:
    """Generates the orchard's trees from the seed: ids 1..N in crop order.

    Per tree: planting year uniform in the crop's range, expected yield = crop yield * U(0.9, 1.1)
    rounded to whole kg, and a random 0/1 bearing phase for alternate-bearing crops.
    """
    rng = make_rng(scenario.seed, STREAM_TREES)
    trees: list[TreeSpec] = []
    for crop in scenario.crops:
        lo, hi = crop.planting_year_range
        for _ in range(crop.tree_count):
            planting_year = int(rng.integers(lo, hi, endpoint=True))
            variation = float(rng.uniform(0.9, 1.1))
            phase = int(rng.integers(0, 2))  # drawn for every tree to keep the stream aligned
            trees.append(
                TreeSpec(
                    tree_id=len(trees) + 1,
                    orchard_id=scenario.orchard.id,
                    crop_id=crop.id,
                    planting_year=planting_year,
                    expected_yield_kg=max(1, round(crop.expected_yield_kg * variation)),
                    bearing_phase=phase if crop.alternate_bearing else None,
                )
            )
    return trees


def scenario_hash(scenario: ScenarioV2) -> str:
    """sha256 hex of the scenario's canonical JSON (sorted keys, no whitespace). Keys added after M5
    are left out while unset, so older scenarios keep their hash."""
    data = scenario.model_dump(mode="json")
    for key in ("harvest_risk", "harvest_policy", "valuation", "exchange"):  # M6.2, M6.3, §11.3, M7.6.4
        if data.get(key) is None:
            data.pop(key, None)
    for key in ("budget_per_marketing_year_sim", "sale_order"):  # M6.3, M4 review
        if data["hal"].get(key) is None:
            data["hal"].pop(key, None)
    if data["behavior"].get("draws") is None:  # M4 review
        data["behavior"].pop("draws", None)
    agreements = [data["default_agreement"], *(s["agreement"] for s in data["seasons"] if s.get("agreement"))]
    for agreement in agreements:  # M11
        if agreement.get("fixed_fee_sim") is None:
            agreement.pop("fixed_fee_sim", None)
    for crop in data["crops"]:  # display only (M5 review): never part of the scenario's identity
        crop.pop("market_note", None)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
