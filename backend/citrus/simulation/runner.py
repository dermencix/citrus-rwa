"""`citrus simulate`: plays a v2 scenario on a local chain (ADR-0002).

A local actor harness, not part of the API: it sends transactions from Anvil's unlocked accounts
(`eth_sendTransaction`, no private keys) and refuses any chain but 31337. All randomness comes from
the scenario seed through named streams, and the run summary is built from the simulation's own
records (never from tx hashes or timestamps), so the same seed gives the same summary hash.

Day loop: the SimClock only advances to days that have work. Per day, in order: genesis and tree
sales, season openings (snapshot + harvest-day choices), plan deadlines (default days + start
harvest), Hal price updates, harvest reports/approvals/claims, sales, trader buys, expired-stock
clean-up, season finalization.
"""

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import Engine, delete
from sqlalchemy.dialects.postgresql import insert
from web3 import Web3
from web3.contract.contract import ContractFunction
from web3.types import RPCEndpoint

from citrus.chain.registry import Registry, call, transact
from citrus.config import Settings, get_settings
from citrus.data.series import WeekPoint, content_hash
from citrus.db.models import (
    Actor,
    Crop,
    HarvestRecommendation,
    HarvestRecommendationDay,
    HarvestRiskDay,
    Orchard,
    PriceObservation,
    ReportEvidence,
    Scenario,
    SimulationRun,
    Tree,
    TreeValuation,
    ValuationBasis,
)
from citrus.db.session import session_scope
from citrus.domain.evidence import evidence_hash
from citrus.metadata.store import publish_trees
from citrus.oracle.feeder import Feeder, Report
from citrus.plan import allocate, cvar, recommend, track, valuation
from citrus.plan import scenarios as plan_scenarios
from citrus.risk.store import load_archive
from citrus.risk.weather import Archive
from citrus.simulation import harvest_risk, model, operations, real
from citrus.simulation.scenario import (
    BPS,
    DRAW_NO_CLAIM,
    DRAW_NO_PLAN,
    DRAW_REPORT_REJECTED,
    DRAW_TREE_BUY,
    DRAW_TREE_ORDER,
    STREAM_BEHAVIOR,
    STREAM_GRADE,
    STREAM_HAL_ORDER,
    STREAM_PRICE,
    STREAM_WEATHER,
    STREAM_YIELD,
    WEI_PER_SIM,
    AgreementSpec,
    CropSpecV2,
    ScenarioV2,
    SeasonSchedule,
    TreeSpec,
    expand_trees,
    make_rng,
    marketing_year_of_day,
    marketing_year_start_day,
    plan_deadline_day,
    scenario_hash,
    season_schedule,
)

if TYPE_CHECKING:
    from citrus.simulation.exchange import SimExchange

ANVIL_CHAIN_ID = 31337
ASSET_TREE, ASSET_HARVEST = 0, 1
NO_EXPIRY = 2**32 - 1  # CitrusMarketplace.NO_EXPIRY: tree listings have no last day
INVESTOR_SPEND_CAP = 0.7  # investors keep part of their SIM for later trades
REFERENCE_SHARE_BPS = 7000  # M11.5: the harvest share a fee is compared with (kumluca-100's)
TREE_BUY_PROBABILITY = 0.85
SNAPSHOT_LEAD_DAYS = 7  # a season opens (and snapshots) this many days before its plan deadline
RESALES_BEFORE_SNAPSHOT = 3  # trees changing hands before a later season's snapshot
HAL_PRICE_PERIOD = 7
BOT_HINT = "Borsa botu (simulate, M7.6.4)"
TRADER_PERIOD = 7
TRADER_PRICE_TOLERANCE = 1.15  # traders buy listings up to 15% above the reference price
TRADER_MAX_SHARE = 0.5  # of a listing per visit
MAX_BATCH = 50  # CitrusSeasonManager.MAX_BATCH (ADR-0011)
SEASON_FINALIZED = 5  # CitrusSeasonManager.SeasonState.Finalized


class SimulationError(RuntimeError):
    pass


def seller_order(
    waiting: list[tuple[str, int]],
    since: dict[tuple[str, int], tuple[int, int]],
    mode: str,
    seed: int,
    day: int,
) -> list[tuple[str, int]]:
    """Order of (actor, lot) sellers at the Hal on `day`. "key": by actor key, then lot (M4);
    "fifo": who began waiting first; "shuffled": a seeded permutation, new every day."""
    ordered = sorted(waiting)
    if mode == "fifo":
        return sorted(ordered, key=lambda k: since[k])
    if mode == "shuffled":
        rng = make_rng(seed, STREAM_HAL_ORDER, day)
        return [ordered[int(i)] for i in rng.permutation(len(ordered))]
    return ordered


def keyed_draw(seed: int, kind: int, *key: int) -> float:
    """`behavior.draws: keyed`: the uniform draw of one behaviour decision, fixed by what it is about."""
    return float(make_rng(seed, STREAM_BEHAVIOR, kind, *key).random())


@dataclass
class SeasonRun:
    spec: SeasonSchedule
    season_id: int = 0
    open_day: int = 0
    trees: list[int] = field(default_factory=list)
    beneficiaries: dict[int, str] = field(default_factory=dict)
    harvest_day: dict[int, int] = field(default_factory=dict)
    planned_per_day: dict[int, int] = field(default_factory=lambda: defaultdict(int))
    weather: float = 1.0
    risk: harvest_risk.SeasonRisk | None = None  # M6.2, only with `harvest_risk`
    plan_set: plan_scenarios.ScenarioSet | None = None  # M6.3/M6.4, seasons with harvest_risk
    recommendation: recommend.Recommendation | None = None  # M6.4 decision panel
    started: bool = False
    finalized: bool = False
    approved: int = 0
    forgot: set[int] = field(default_factory=set)  # trees left to the producer's default day
    paid: set[int] = field(default_factory=set)  # trees whose service fee was paid (M11)


@dataclass
class RunResult:
    run_id: int
    seed: int
    scenario_hash: str
    summary: dict[str, Any]
    summary_hash: str
    final_day: int  # the day the chain's clock reached
    transactions: int
    requested_day: int | None = None  # `until`, None for a run to the end
    complete: bool = True  # False: stopped on purpose at `requested_day`, continue in the web app
    operations: dict[str, Any] = field(default_factory=dict)  # operations.build(); off the hash
    price_fill: dict[str, dict[str, int]] = field(default_factory=dict)  # crop -> fill_stats(); off the hash
    feed_paths: dict[str, int] = field(default_factory=dict)  # feed reports: submit / admin; off the hash
    exchange: dict[str, Any] | None = None  # M7.6.4 market quality (rounds); off the hash


class Simulator:
    def __init__(
        self,
        registry: Registry,
        engine: Engine,
        scenario: ScenarioV2,
        *,
        log: Callable[[str], None],
        settings: Settings | None = None,
    ):
        if registry.deployment.chain_id != ANVIL_CHAIN_ID or registry.w3.eth.chain_id != ANVIL_CHAIN_ID:
            raise SimulationError("citrus simulate only runs on a local Anvil chain (31337)")
        # web3's validation middleware asks the node for its chain id around every call and
        # transaction (about 11 eth_chainId per transaction, over half of all requests). The chain
        # was checked just above and cannot change under a run, so the provider caches that answer.
        registry.w3.provider.cache_allowed_requests = True
        registry.w3.provider.cacheable_requests = {RPCEndpoint("eth_chainId")}
        self.registry = registry
        self.w3: Web3 = registry.w3
        self.engine = engine
        self.sc = scenario
        self.log = log
        self.c = {name: registry.contract(name) for name in registry.contracts}
        self.trees = expand_trees(scenario)
        self.tree_by_id = {t.tree_id: t for t in self.trees}
        self.addr = {a.key: Web3.to_checksum_address(a.address) for a in scenario.actors}
        self.investors = [a.key for a in scenario.investors]
        self.behavior_rng = make_rng(scenario.seed, STREAM_BEHAVIOR)
        self.today = 0
        self.tx_count = 0
        self.seasons: list[SeasonRun] = []
        self.prices: dict[int, dict[tuple[int, int], int]] = {}
        self.lots: dict[int, dict[str, Any]] = {}  # lot -> crop, grade, expiry, year, spec
        self.no_claim: dict[tuple[str, int], bool] = {}
        self.hal_queue: dict[tuple[str, int], int] = defaultdict(int)  # (actor, lot) -> grams
        self.queued_since: dict[tuple[str, int], tuple[int, int]] = {}  # -> (day, seq) it began waiting
        self.queue_seq = 0
        # Operational measures (operations.py); off the summary hash.
        self.claimed_grams = 0
        self.hal_block: dict[tuple[str, int], str] = {}  # last reason the Hal turned a seller away
        self.hal_unsold: dict[str, int] = defaultdict(int)  # reason -> grams expired in the queue
        self.hal_waits: list[tuple[int, int]] = []  # (days waited, grams sold)
        self.expired_waiting = 0
        self.expired_other = 0
        # The share a holder neither sells to the Hal nor lists (1 - sell_to_hal - list_on_market):
        # counted as the holder's own consumption in the report, though the chain burns it as waste.
        self.kept: dict[tuple[str, int], int] = defaultdict(int)
        self.kept_consumed = 0
        self.cleaned_lots: set[int] = set()
        self.listing_kind: dict[int, tuple[int, int]] = {}  # listing -> (asset type, token id)
        self.closed_listings: set[int] = set()  # filled or cancelled: never active again
        self.records: dict[str, list[Any]] = defaultdict(list)
        # Tree valuation rows written at plan time (ADR-0008); the outcome reads them (M11.5).
        self.valuation_values: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        self.report_seq = 0
        self.price_source: dict[int, dict[int, str]] = {}  # crop -> day -> source
        self.price_ref: dict[int, dict[int, str]] = {}  # crop -> day -> week content hash
        self.data_parts: dict[str, str] = {}  # what real data this run used (-> data_hash)
        self.weather_years: list[int] = []
        self.price_week: dict[int, dict[int, WeekPoint]] = {}  # crop -> day -> real week behind it
        self.price_real_date: dict[int, dict[int, date]] = {}  # crop -> day -> real date it replays
        self.feed_paths: dict[str, int] = {"submit": 0, "admin": 0}  # feed reports by path; off the hash
        self.price_fill: dict[str, dict[str, int]] = {}  # crop code -> RealPrices.fill_stats(); off the hash
        self.hal_configured: dict[int, tuple[int, int]] = {}  # crop -> (marketing year, limit)
        has_feeder = any(a.key == "feeder" for a in scenario.actors)
        self.feeder = (
            Feeder(registry, engine, self.addr["feeder"], admin=self.addr["admin"]) if has_feeder else None
        )
        self.feeder_txs_seen = 0
        self.feed_day: dict[int, int] = {}  # crop -> last day the feeder reported it
        self.risk_evidence: dict[tuple[int, int], dict[str, object]] = {}  # (season, tree) -> M6.2 detail
        self.price_points: dict[int, list[WeekPoint]] = {}  # crop -> weekly real prices (real modes)
        self.price_rows: dict[int, dict[date, list[list[str]]]] = {}  # crop -> week -> its source rows
        self.archive: Archive | None = None  # hourly weather (harvest_risk)
        self.hal_refilled: set[int] = set()  # marketing years topped up (M6.3)
        self.recommendation_dates: dict[int, date] = {}  # season index -> real as-of date (M6.4)
        # M7.6.4: the spot exchange, only with the scenario's `exchange:` section.
        self.exchange: SimExchange | None = None
        if scenario.exchange is not None:
            from citrus.simulation.exchange import SimExchange as _SimExchange

            self.exchange = _SimExchange(self, settings or get_settings())

    # ------------------------------------------------------------------ chain helpers

    def send(self, fn: ContractFunction, sender: str) -> None:
        # Raw JSON-RPC with ABI encoding worked out once per function (citrus.chain.registry):
        # web3's own transact/call spent more time encoding, validating and looking up gas and fees
        # than Anvil spent executing.
        if not transact(self.w3, fn, self.addr[sender]):
            raise SimulationError(f"tx reverted: {fn.fn_name} from {sender}")
        self.tx_count += 1

    def read(self, fn: ContractFunction) -> Any:
        """`fn.call()`, same values, see `send`."""
        return call(self.w3, fn)

    def advance_to(self, day: int) -> None:
        if day > self.today:
            self.send(self.c["SimClock"].functions.advanceTo(day), "admin")
            self.today = day

    def balance(self, actor: str, lot: int) -> int:
        return self.read(self.c["CitrusHarvestToken"].functions.balanceOf(self.addr[actor], lot))

    def sim_balance(self, actor: str) -> int:
        return self.read(self.c["MockSIM"].functions.balanceOf(self.addr[actor]))

    def actor_of(self, address: str) -> str:
        for key, a in self.addr.items():
            if a.lower() == address.lower():
                return key
        raise SimulationError(f"unknown account {address}")

    def ref_price(self, crop: int, grade: int, day: int) -> int:
        price = self.prices[crop][(day, grade)]
        if self.sc.exchange is not None and self.sc.exchange.shocks:
            price = max(1, price * (BPS + self.sc.exchange.level_bps(day)) // BPS)  # M7.6.4 shocks
        return price

    def random(self) -> float:
        return float(self.behavior_rng.random())

    def draw(self, kind: int, *key: int) -> float:
        """One behaviour decision's draw: the next number of the shared stream (default, M4), or
        under `behavior.draws: keyed` a draw of its own, so event order cannot shift it."""
        if self.sc.behavior.draws == "keyed":
            return keyed_draw(self.sc.seed, kind, *key)
        return self.random()

    # ------------------------------------------------------------------ setup

    def seed_offchain(self) -> None:
        sc = self.sc
        with session_scope(self.engine) as s:
            s.merge(Scenario(id=1, name=sc.name, start_date=sc.start_date))
            s.execute(delete(Actor))
            for a in sc.actors:
                s.add(
                    Actor(
                        address=a.address.lower(), key=a.key, label=a.label, hint=a.hint, anvil_index=a.index
                    )
                )
            if self.exchange is not None:
                # The exchange's bots: the live measures find the market maker by its key.
                for key, label, index, kind in self.exchange.bot_actors():
                    address = self.w3.eth.accounts[index].lower()
                    s.add(
                        Actor(
                            address=address, key=key, label=label, hint=BOT_HINT, anvil_index=index, kind=kind
                        )
                    )
            for c in sc.crops:
                s.merge(
                    Crop(
                        crop_id=c.id,
                        code=c.code,
                        name=c.name,
                        variety=c.variety,
                        market_source=c.market_series.describe() if c.market_series else None,
                        market_note=c.market_note,
                    )
                )
            o = sc.orchard
            s.merge(
                Orchard(
                    orchard_id=o.id,
                    name=o.name,
                    location_id=o.location_id,
                    region=o.region,
                    producer_address=o.producer.lower(),
                )
            )
            s.flush()
            for t in self.trees:
                s.merge(
                    Tree(
                        tree_id=t.tree_id,
                        orchard_id=t.orchard_id,
                        crop_id=t.crop_id,
                        planting_year=t.planting_year,
                        expected_yield_kg=t.expected_yield_kg,
                    )
                )
            # Lots appear on chain later; the indexer publishes theirs.
            publish_trees(s, get_settings().public_base_url)

    def plan(self) -> int:
        """Season calendars and the reference price series; returns the last simulated day."""
        end = 0
        for spec in self.sc.seasons:
            schedule = season_schedule(self.sc, spec)
            run = SeasonRun(spec=schedule)
            run.open_day = max(1, schedule.plan_deadline_day - SNAPSHOT_LEAD_DAYS)
            run.trees = [t.tree_id for t in self.trees if t.crop_id == schedule.crop_id]
            if self.sc.weather.mode == "replay":
                with session_scope(self.engine) as s:
                    run.weather, year = real.season_weather(s, self.sc, len(self.seasons))
                self.weather_years.append(year)
                self.data_parts[f"weather:{len(self.seasons)}"] = (
                    f"{self.sc.weather.location}:{year}:{run.weather:.6f}"
                )
            elif self.sc.weather.mode == "model":
                run.weather = model.season_weather(
                    make_rng(self.sc.seed, STREAM_WEATHER, schedule.crop_id, schedule.marketing_year),
                    self.sc.crop(schedule.crop_id),
                )
            self.seasons.append(run)
            # Last harvest week end + shelf life + one day to clear expired stock.
            end = max(end, schedule.window_end_day + 7 + schedule.shelf_life_days + 1)
        days = range(0, end + 1)
        if self.sc.prices.mode == "model":
            for crop in self.sc.crops:
                self.prices[crop.id] = model.reference_price_series(
                    make_rng(self.sc.seed, STREAM_PRICE, crop.id), crop, self.sc, days
                )
                self.price_source[crop.id] = dict.fromkeys(days, f"sim:{self.sc.name}")
        else:
            with session_scope(self.engine) as s:
                # One snapshot for the CPI, the weekly points and the rows the evidence will cite.
                s.connection(execution_options={"isolation_level": "REPEATABLE READ"})
                weekly = {c.id: real.crop_series(s, self.sc, c) for c in self.sc.crops}
                years = real.data_years(s)
            series = {crop_id: w.points for crop_id, w in weekly.items()}
            self.price_points = series
            self.price_rows = {crop_id: w.rows for crop_id, w in weekly.items()}
            for crop in self.sc.crops:
                rp = real.crop_prices(
                    self.sc, crop, series[crop.id], days, make_rng(self.sc.seed, STREAM_PRICE, 0), years
                )
                self.prices[crop.id] = rp.prices
                self.price_source[crop.id] = rp.source
                self.price_week[crop.id] = rp.week
                self.price_real_date[crop.id] = rp.real_date
                self.price_ref[crop.id] = {
                    d: content_hash([w]) for d, w in rp.week.items() if rp.source[d] == "halgov"
                }
                self.data_parts[f"prices:{crop.code}"] = rp.series_hash
                fill = self.price_fill[crop.code] = rp.fill_stats()
                self.log(
                    f"fiyat {crop.code}: {self.sc.prices.mode}, "
                    f"{len(days) - fill['filled_days']} gün gerçek, {fill['filled_days']} gün dolduruldu "
                    f"({fill['filled_weeks']} hafta, gerçek haftaya en çok "
                    f"{fill['max_fill_distance_days']} gün)"
                )
        if self.sc.weather.mode == "dates":
            self.plan_dated_weather()
        if self.sc.harvest_risk is not None:
            self.plan_scenarios()
        values = self.plan_valuation() if self.sc.valuation is not None else []
        self.valuation_values = values  # M11.5: the outcome's tree values and equivalent fees
        with session_scope(self.engine) as s:
            s.execute(delete(TreeValuation))
            s.execute(delete(ValuationBasis))
            for basis_row, tree_rows in values:
                s.add(ValuationBasis(**basis_row))
                s.execute(insert(TreeValuation).values(tree_rows))
            s.execute(delete(HarvestRecommendationDay))
            s.execute(delete(HarvestRecommendation))
            for rec_row, day_rows in self.recommendation_rows():
                s.add(HarvestRecommendation(**rec_row))
                s.execute(insert(HarvestRecommendationDay).values(day_rows))
            s.execute(delete(HarvestRiskDay))
            risk_rows = self.risk_rows()
            for i in range(0, len(risk_rows), 2_000):
                s.execute(insert(HarvestRiskDay).values(risk_rows[i : i + 2_000]))
            s.execute(delete(PriceObservation))
            rows = [
                {
                    "crop_id": crop_id,
                    "grade": grade,
                    "day": day,
                    "price_per_gram_wei": Decimal(price),
                    "source": self.price_source[crop_id][day],
                    "source_ref": self.price_ref.get(crop_id, {}).get(day),
                    "real_date": self.price_real_date.get(crop_id, {}).get(day),
                }
                for crop_id, series in self.prices.items()
                for (day, grade), price in series.items()
            ]
            for i in range(0, len(rows), 2_000):
                s.execute(insert(PriceObservation).values(rows[i : i + 2_000]))
        return end

    def plan_dated_weather(self) -> None:
        """`weather.mode=dates`: each season's factor (and, with `harvest_risk`, its day-by-day risk)
        from the real marketing year its prices replay (ADR-0005)."""
        risk = self.sc.harvest_risk
        archive = None
        if risk is not None:
            with session_scope(self.engine) as s:
                archive = load_archive(s, self.sc.weather.location)
            self.data_parts["weather_hourly"] = archive.content_hash
            self.archive = archive
        for i, run in enumerate(self.seasons):
            spec, crop = run.spec, self.sc.crop(run.spec.crop_id)
            real_date = self.price_real_date[crop.id]
            year = real.marketing_year_of(real_date[spec.window_start_day])
            on_tree = risk is not None and risk.params(crop.code) is not None
            with session_scope(self.engine) as s:
                run.weather = real.season_weather_of_year(s, self.sc, year, frost=not on_tree)
            self.weather_years.append(year)
            self.data_parts[f"weather:{i}"] = f"{self.sc.weather.location}:{year}:{run.weather:.6f}"
            if archive is not None:
                run.risk = harvest_risk.build(archive, self.sc, crop, spec, real_date, run.weather)
                if run.risk is not None:
                    e = run.risk.expected
                    self.log(
                        f"hasat riski {crop.code} {spec.marketing_year}: {run.risk.profile}, "
                        f"gerçek yıl {year}, beklenen kalan %{100 * e.survival.min():.0f}"
                        f"–%{100 * e.survival.max():.0f} ({e.years[0]}–{e.years[-1]})"
                    )

    def scenario_set(
        self, run: SeasonRun, as_of_day: int
    ) -> tuple[plan_scenarios.Decision, plan_scenarios.ScenarioSet]:
        """M6.3 scenarios for one season, as of the real date `as_of_day` replays (only data known
        then). Raises ScenarioDataError without enough history."""
        assert self.sc.harvest_risk is not None and self.archive is not None
        spec, crop = run.spec, self.sc.crop(run.spec.crop_id)
        params = self.sc.harvest_risk.params(crop.code)
        assert params is not None
        real_date = self.price_real_date[crop.id]
        real_start = real_date[spec.window_start_day]
        year = real.marketing_year_of(real_start)
        first = (real_start - date(year, 9, 1)).days
        decision = plan_scenarios.Decision(
            year=year,
            window=(first, first + spec.window_end_day - spec.window_start_day),
            as_of=real_date[as_of_day],
        )
        if decision.as_of > real_start:
            raise SimulationError(f"{crop.code}: the decision falls after the window starts")
        sset = plan_scenarios.build(
            self.archive,
            self.price_points[crop.id],
            params,
            decision,
            base_grades=model.grade_probabilities(1.0),
            rain_block_mm=self.sc.harvest_risk.rain_block_mm,
            grade_factors_bps=self.sc.hal.grade_factors_bps,
            multiplier=self.sc.price_multiplier,
        )
        return decision, sset

    def plan_valuation(self) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        """§11.3 (ADR-0008): tree values as of day 0 (before the producer's tree sale) and as of each
        season opening. A basis is the lambda = 0 value per kg of the crop's next season; every tree
        of the crop gets its expected flows from that season until `max_age`. Off-chain only: it
        never enters the summary hash."""
        spec = self.sc.valuation
        assert spec is not None and self.sc.harvest_risk is not None
        bases: list[tuple[int, SeasonRun, date, plan_scenarios.ScenarioSet]] = []
        first: dict[int, SeasonRun] = {}
        for run in self.seasons:
            cur = first.get(run.spec.crop_id)
            if cur is None or run.spec.marketing_year < cur.spec.marketing_year:
                first[run.spec.crop_id] = run
        for crop_id, run in sorted(first.items()):
            if self.sc.harvest_risk.params(self.sc.crop(crop_id).code) is None:
                continue
            try:
                decision, sset = self.scenario_set(run, 0)
            except plan_scenarios.ScenarioDataError as e:
                self.log(f"ağaç değeri yok {self.sc.crop(crop_id).code} gün 0: {e}")
                continue
            bases.append((0, run, decision.as_of, sset))
        for i, run in enumerate(self.seasons):
            if run.plan_set is not None:
                bases.append((run.open_day, run, self.recommendation_dates[i], run.plan_set))

        out = []
        for as_of_day, run, as_of_date, sset in bases:
            crop = self.sc.crop(run.spec.crop_id)
            b = valuation.basis(sset, alpha=self.sc.policy.alpha)
            row = {
                "crop_id": crop.id,
                "as_of_day": as_of_day,
                "as_of_date": as_of_date,
                "marketing_year": run.spec.marketing_year,
                "model_version": valuation.MODEL_VERSION,
                "input_hash": "0x" + sset.digest,
                "scenarios": b.scenarios,
                "price_years": list(sset.price_years),
                "value_per_kg": Decimal(f"{b.value_per_kg:.6f}"),
                "tail_per_kg": Decimal(f"{b.tail_per_kg:.6f}"),
                "discount_rate": Decimal(str(spec.discount_rate)),
                "max_age": spec.max_age,
                "share_bps": self.sc.default_agreement.beneficiary_share_bps,
            }
            trees, per_tree = [], []
            for tree in (t for t in self.trees if t.crop_id == crop.id):
                last = tree.planting_year + spec.max_age
                years: list[valuation.Season] = []
                for y in range(run.spec.marketing_year, last + 1):
                    terms = self.agreement_for(crop.id, y)
                    # K13 (ADR-0013): the fee is due on the plan deadline, the share at the cash day.
                    fee_day = plan_deadline_day(self.sc, crop, y)
                    years.append(
                        (y, self.cash_day(crop, y), terms.beneficiary_share_bps, terms.fee_wei, fee_day)
                    )
                flows = valuation.flows(tree, years, value_per_kg=b.value_per_kg, max_age=spec.max_age)
                per_tree.append(flows)
                trees.append(
                    {
                        "tree_id": tree.tree_id,
                        "as_of_day": as_of_day,
                        "crop_id": crop.id,
                        "flows": [f.row() for f in flows],
                    }
                )
            out.append((row, trees))
            pv = [valuation.present_value(f, as_of_day, spec.discount_rate) for f in per_tree]
            self.log(
                f"ağaç değeri {crop.code} gün {as_of_day}: {b.value_per_kg:.1f} SIM/kg, "
                f"ortalama {sum(pv) / len(pv) / WEI_PER_SIM:,.0f} SIM (liste {crop.list_price_sim:,} SIM)"
            )
        return out

    def cash_day(self, crop: CropSpecV2, marketing_year: int) -> int:
        """The middle of the crop's harvest window in `marketing_year` (when a season's cash comes)."""
        lo, hi = crop.harvest_window
        return marketing_year_start_day(self.sc, marketing_year) + (lo + hi) // 2

    def agreement_for(self, crop_id: int, marketing_year: int) -> AgreementSpec:
        """The agreement of a scheduled season, else the scenario's default agreement."""
        for s in self.sc.seasons:
            if s.crop == crop_id and s.marketing_year == marketing_year and s.agreement is not None:
                return s.agreement
        return self.sc.default_agreement

    def plan_scenarios(self) -> None:
        """Each risk season's scenario set as of its opening date: the optimizer policy decides with it
        (M6.3, ADR-0006) and the decision panel shows the recommendation built from it (M6.4,
        ADR-0007). Seasons of crops without a risk profile keep the naive rule. With the naive policy
        a season without enough history simply gets no recommendation, and nothing enters the
        summary hash."""
        optimizer = self.sc.policy.kind == "optimizer"
        assert self.sc.harvest_risk is not None
        for i, run in enumerate(self.seasons):
            spec, crop = run.spec, self.sc.crop(run.spec.crop_id)
            if self.sc.harvest_risk.params(crop.code) is None:
                continue
            try:
                decision, run.plan_set = self.scenario_set(run, run.open_day)
            except plan_scenarios.ScenarioDataError as e:
                if optimizer:
                    raise SimulationError(f"{crop.code} {spec.marketing_year}: {e}") from e
                self.log(f"hasat önerisi yok {crop.code} {spec.marketing_year}: {e}")
                continue
            run.recommendation = recommend.recommend(run.plan_set, alpha=self.sc.policy.alpha)
            self.recommendation_dates[i] = decision.as_of
            if optimizer:
                self.data_parts[f"plan:{i}"] = run.plan_set.digest
            self.log(
                f"hasat planı {crop.code} {spec.marketing_year}: {run.plan_set.r.shape[0]} senaryo "
                f"(hava {run.plan_set.weather_years[0]}–{run.plan_set.weather_years[-1]}, "
                f"fiyat {', '.join(map(str, run.plan_set.price_years))})"
            )

    def recommendation_rows(self) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        out = []
        for i, run in enumerate(self.seasons):
            rec = run.recommendation
            if rec is None:
                continue
            spec = run.spec
            first = spec.window_start_day
            key = {"crop_id": spec.crop_id, "marketing_year": spec.marketing_year}
            splits = {
                recommend.lam_key(sp.lam): {
                    "days": [[first + j, share] for j, share in sp.shares],
                    "mean": round(sp.mean, 6),
                    "tail": round(sp.tail, 6),
                }
                for sp in rec.splits
            }
            row = {
                **key,
                "as_of_day": run.open_day,
                "as_of_date": self.recommendation_dates.get(i),
                "window_start_day": first,
                "model_version": recommend.MODEL_VERSION,
                "input_hash": "0x" + rec.digest,
                "source": "simulate",
                "scenarios": rec.scenarios,
                "weather_from": rec.weather_years[0],
                "weather_to": rec.weather_years[-1],
                "price_years": list(rec.price_years),
                "alpha": Decimal(str(rec.alpha)),
                "splits": splits,
            }

            def dec(x: float) -> Decimal:
                return Decimal(f"{x:.6f}")

            days = [
                {
                    **key,
                    "day": first + d.index,
                    "mean": dec(d.mean),
                    "tail90": dec(d.tail90),
                    "tail95": dec(d.tail95),
                    "p_loss": dec(d.p_loss),
                    "price_b": dec(d.price_b),
                    "survival": dec(d.survival),
                    "quality": dec(d.quality),
                    "p_rain": dec(d.p_rain),
                }
                for d in rec.days
            ]
            out.append((row, days))
        return out

    def risk_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []

        def dec(x: object) -> Decimal:
            return Decimal(f"{float(x):.6f}")  # type: ignore[arg-type]

        for run in self.seasons:
            r = run.risk
            if r is None:
                continue
            e = r.expected
            for i, day in enumerate(range(r.window_start_day, r.window_end_day + 1)):
                rows.append(
                    {
                        "crop_id": run.spec.crop_id,
                        "marketing_year": run.spec.marketing_year,
                        "day": day,
                        "profile": r.profile,
                        "survival": dec(e.survival[i]),
                        "p_a": dec(e.grades[i, 0]),
                        "p_b": dec(e.grades[i, 1]),
                        "p_c": dec(e.grades[i, 2]),
                        "p_rain": dec(e.p_rain[i]),
                        "p_frost": dec(e.p_frost[i]),
                        "p_crack": dec(e.p_crack[i]),
                        "reference_from": e.years[0],
                        "reference_to": e.years[-1],
                    }
                )
        return rows

    # ------------------------------------------------------------------ day 0

    def genesis(self) -> None:
        sim, trees_c = self.c["MockSIM"], self.c["CitrusTreeNFT"]
        for a in self.sc.actors:
            if a.sim_genesis_wei:
                self.send(sim.functions.mint(self.addr[a.key], a.sim_genesis_wei, "genesis"), "admin")
        self.send(
            sim.functions.mint(self.c["HalBuyer"].address, self.sc.hal.budget_wei, "hal budget"), "admin"
        )
        for t in self.trees:
            self.send(trees_c.functions.mint(self.addr["producer"], t.tree_id, t.crop_id), "admin")
        market = self.c["CitrusMarketplace"].address
        for key in ["producer", *self.investors, "buyer"]:
            self.send(trees_c.functions.setApprovalForAll(market, True), key)
            self.send(self.c["CitrusHarvestToken"].functions.setApprovalForAll(market, True), key)
            self.send(
                self.c["CitrusHarvestToken"].functions.setApprovalForAll(self.c["HalBuyer"].address, True),
                key,
            )
            self.send(sim.functions.approve(market, 2**256 - 1), key)
        if self.fee_seasons:  # M11: beneficiaries pay service fees through the season manager
            for key in self.investors:
                self.send(sim.functions.approve(self.c["CitrusSeasonManager"].address, 2**256 - 1), key)
        if self.exchange is not None:
            self.exchange.setup()
        self.log(f"genesis: {len(self.trees)} ağaç, {len(self.sc.actors)} aktör")

    def sell_trees(self) -> None:
        """The producer lists every tree; investors buy some, the rest stays with the producer."""
        market = self.c["CitrusMarketplace"]
        rng = (
            make_rng(self.sc.seed, STREAM_BEHAVIOR, DRAW_TREE_ORDER)
            if self.sc.behavior.draws == "keyed"
            else self.behavior_rng
        )
        order = [int(i) for i in rng.permutation([t.tree_id for t in self.trees])]
        budget = {k: int(self.sim_balance(k) * INVESTOR_SPEND_CAP) for k in self.investors}
        listing: dict[int, int] = {}
        for tree_id in order:
            price = self.sc.crop(self.tree_by_id[tree_id].crop_id).list_price_sim * WEI_PER_SIM
            self.send(market.functions.list(ASSET_TREE, tree_id, 1, price, NO_EXPIRY), "producer")
            listing[tree_id] = self.read(market.functions.listingCount())
        sold = 0
        for i, tree_id in enumerate(order):
            price = self.sc.crop(self.tree_by_id[tree_id].crop_id).list_price_sim * WEI_PER_SIM
            buyer = self.investors[i % len(self.investors)]
            if budget[buyer] >= price and self.draw(DRAW_TREE_BUY, tree_id) < TREE_BUY_PROBABILITY:
                snapshots = self.read(
                    self.c["CitrusTreeNFT"].functions.snapshotCount(self.tree_by_id[tree_id].crop_id)
                )
                self.send(market.functions.buy(listing[tree_id], 1, price, snapshots), buyer)
                budget[buyer] -= price
                sold += 1
                self.records["tree_sales"].append([tree_id, buyer, price])
            else:
                self.send(market.functions.cancel(listing[tree_id]), "producer")
        self.log(f"ağaç satışı: {sold}/{len(order)} ağaç yatırımcılara geçti")

    def resell_trees(self, crop_id: int) -> None:
        """A few trees change hands before a later season's snapshot (§4.4: rights follow the snapshot)."""
        market, trees_c = self.c["CitrusMarketplace"], self.c["CitrusTreeNFT"]
        owned = [
            (t, self.actor_of(self.read(trees_c.functions.ownerOf(t))))
            for t in sorted(x.tree_id for x in self.trees if x.crop_id == crop_id)
        ]
        candidates = [(t, o) for t, o in owned if o in self.investors]
        for tree_id, seller in candidates[:RESALES_BEFORE_SNAPSHOT]:
            buyer = next(k for k in self.investors if k != seller)
            price = self.sc.crop(crop_id).list_price_sim * WEI_PER_SIM * 11 // 10
            if self.sim_balance(buyer) < price:
                continue
            self.send(market.functions.list(ASSET_TREE, tree_id, 1, price, NO_EXPIRY), seller)
            snapshots = self.read(trees_c.functions.snapshotCount(crop_id))
            self.send(
                market.functions.buy(self.read(market.functions.listingCount()), 1, price, snapshots), buyer
            )
            self.records["tree_resales"].append([self.today, tree_id, seller, buyer])

    # ------------------------------------------------------------------ seasons

    def open_season(self, run: SeasonRun) -> None:
        seasons, spec = self.c["CitrusSeasonManager"], run.spec
        later = any(
            r.spec.crop_id == spec.crop_id and r.spec.marketing_year < spec.marketing_year
            for r in self.seasons
        )
        if later:
            self.resell_trees(spec.crop_id)
        cfg = (
            spec.crop_id,
            spec.marketing_year,
            self.sc.orchard.location_id,
            self.addr["producer"],
            spec.window_start_day,
            spec.window_end_day,
            spec.plan_deadline_day,
            spec.daily_capacity,
            spec.shelf_life_days,
            spec.storage_class,
            (spec.agreement_kind, spec.beneficiary_share_bps, spec.fee_wei),
        )
        self.send(seasons.functions.openSeason(cfg), "admin")
        run.season_id = self.read(seasons.functions.seasonCount())
        self.send(seasons.functions.beginSnapshot(run.season_id), "admin")
        self.send(seasons.functions.snapshotBatch(run.season_id, run.trees), "admin")
        self.send(seasons.functions.finalizeSnapshot(run.season_id), "admin")
        for tree_id in run.trees:
            run.beneficiaries[tree_id] = self.actor_of(
                self.read(seasons.functions.getTreeSeason(run.season_id, tree_id))[0]
            )
        if spec.fee_wei:
            self.pay_fees(run)

        crop = self.sc.crop(spec.crop_id)
        window = range(spec.window_start_day, spec.window_end_day + 1)
        # One draw per tree, in tree order, whatever the policy: the same trees "forget" (the
        # producer assigns them a default day after the deadline) under both policies.
        p = self.sc.behavior.no_plan_probability
        year = spec.marketing_year
        run.forgot = {t for t in run.trees if self.draw(DRAW_NO_PLAN, spec.crop_id, year, t) < p}
        planning = [t for t in run.trees if t not in run.forgot]
        if run.plan_set is not None and self.sc.policy.kind == "optimizer":
            self.choose_by_plan(run, planning)
        else:
            for tree_id in planning:
                free = [d for d in window if run.planned_per_day[d] < spec.daily_capacity]
                expected = model.expected_tree_grams(self.tree_by_id[tree_id], spec.marketing_year)
                risk = run.risk.expected_by_day() if run.risk is not None else None
                self.choose(run, tree_id, model.best_harvest_day(free, expected, self.sc, crop, risk))
        self.send_choices(run, planning)
        label = f"{spec.marketing_year}/{(spec.marketing_year + 1) % 100:02d}"
        self.log(
            f"sezon #{run.season_id} {crop.code} {label}: "
            f"{len(run.trees)} ağaç, {len(run.harvest_day)} gün seçti"
        )

    @property
    def fee_seasons(self) -> bool:
        """Any fixed-fee or hybrid season (M11). Without one, no fee transaction or record is made."""
        return any(r.spec.fee_wei for r in self.seasons)

    def pay_fees(self, run: SeasonRun) -> None:
        """K12 (ADR-0013): right after the snapshot each beneficiary, in order of their first tree,
        pays the service fee of their trees in ascending order as far as their SIM goes. No draw:
        the balance alone decides. The producer's own trees owe nothing. An unpaid tree forfeits its
        share to the producer when its report is approved."""
        seasons, fee = self.c["CitrusSeasonManager"], run.spec.fee_wei
        by_owner: dict[str, list[int]] = {}
        for tree_id in run.trees:
            owner = run.beneficiaries[tree_id]
            if owner != "producer":
                by_owner.setdefault(owner, []).append(tree_id)
        for owner, owned in by_owner.items():
            ids = sorted(owned)
            paying = ids[: min(len(ids), self.sim_balance(owner) // fee)]
            for i in range(0, len(paying), MAX_BATCH):
                self.send(seasons.functions.payServiceFees(run.season_id, paying[i : i + MAX_BATCH]), owner)
            run.paid.update(paying)
            self.records["fee_payments"].append(
                [run.season_id, owner, len(paying), len(ids) - len(paying), str(fee * len(paying))]
            )
        owed = sum(len(ids) for ids in by_owner.values())
        self.log(f"sezon #{run.season_id}: {len(run.paid)}/{owed} ağacın hizmet bedeli ödendi")

    def choose(self, run: SeasonRun, tree_id: int, day: int) -> None:
        """Records a beneficiary's choice; `send_choices` writes them to the chain."""
        run.harvest_day[tree_id] = day
        run.planned_per_day[day] += 1

    def send_choices(self, run: SeasonRun, trees: list[int]) -> None:
        """ADR-0011: one `chooseHarvestDays` per beneficiary (ascending tree ids, MAX_BATCH per call),
        in the order of each beneficiary's first tree. Initial plans only fill days, so the per-day
        totals and every choice are the same as with one transaction per tree."""
        seasons = self.c["CitrusSeasonManager"]
        by_owner: dict[str, list[int]] = {}
        for tree_id in trees:
            by_owner.setdefault(run.beneficiaries[tree_id], []).append(tree_id)
        for owner, owned in by_owner.items():
            ids = sorted(owned)
            for i in range(0, len(ids), MAX_BATCH):
                chunk = ids[i : i + MAX_BATCH]
                days = [run.harvest_day[t] for t in chunk]
                self.send(seasons.functions.chooseHarvestDays(run.season_id, chunk, days), owner)

    def choose_by_plan(self, run: SeasonRun, planning: list[int]) -> None:
        """M6.3 optimizer: each beneficiary (in order of their first tree) splits their trees over the
        days still free by the mean-CVaR LP, then rounds to whole trees (ADR-0006)."""
        assert run.plan_set is not None
        spec, policy = run.spec, self.sc.policy
        days = list(range(spec.window_start_day, spec.window_end_day + 1))
        groups: dict[str, list[int]] = {}
        for tree_id in planning:
            groups.setdefault(run.beneficiaries[tree_id], []).append(tree_id)
        for owner, trees in groups.items():
            free = [spec.daily_capacity - run.planned_per_day[d] for d in days]
            n = len(trees)
            split = cvar.solve(
                run.plan_set.r,
                run.plan_set.w,
                lam=policy.lam,
                alpha=policy.alpha,
                cap=[f / n for f in free],
            )
            counts = allocate.trees_per_day(split.x, n, free)
            for tree_id, day in sorted(allocate.assign(sorted(trees), days, counts).items()):
                self.choose(run, tree_id, day)
            self.records["harvest_plans"].append(
                [
                    run.season_id,
                    owner,
                    n,
                    [[d, k] for d, k in zip(days, counts, strict=True) if k],
                    round(split.mean, 4),
                    round(split.tail, 4),
                ]
            )

    def start_harvest(self, run: SeasonRun) -> None:
        seasons, spec = self.c["CitrusSeasonManager"], run.spec
        defaults: list[int] = []
        for tree_id in run.trees:
            if tree_id in run.harvest_day:
                continue
            day = next(
                d
                for d in range(spec.window_start_day, spec.window_end_day + 1)
                if run.planned_per_day[d] < spec.daily_capacity
            )  # ADR-0002: first day with capacity
            run.harvest_day[tree_id] = day
            run.planned_per_day[day] += 1
            defaults.append(tree_id)
        # ADR-0011: the producer writes every default day in as few transactions as possible.
        ids = sorted(defaults)
        for i in range(0, len(ids), MAX_BATCH):
            chunk = ids[i : i + MAX_BATCH]
            days = [run.harvest_day[t] for t in chunk]
            self.send(seasons.functions.producerSetHarvestDays(run.season_id, chunk, days), "producer")
        self.send(seasons.functions.startHarvest(run.season_id), "admin")
        run.started = True

    def harvest(self, run: SeasonRun, run_id: int) -> None:
        seasons = self.c["CitrusSeasonManager"]
        spec, crop = run.spec, self.sc.crop(run.spec.crop_id)
        todays = sorted(t for t, d in run.harvest_day.items() if d == self.today)
        touched: set[tuple[str, int]] = set()
        for tree_id in todays:
            tree = self.tree_by_id[tree_id]
            stream = (spec.crop_id, spec.marketing_year, tree_id)
            wet = False
            if run.risk is not None and not run.risk.harvestable(self.today):
                if self.postpone(run, tree_id):
                    continue
                wet = True  # no later day left in the window: picked in the rain
            grams = model.tree_yield_grams(
                make_rng(self.sc.seed, STREAM_YIELD, *stream), tree, spec.marketing_year, run.weather
            )
            grade_rng = make_rng(self.sc.seed, STREAM_GRADE, *stream)
            if run.risk is None:
                grade = model.grade_for(grade_rng, run.weather)
            else:
                grams = max(1, grams * run.risk.survival_ppm(self.today) // model.PPM)
                grade = model.grade_from_probs(grade_rng, run.risk.grades(self.today, wet=wet))
                self.risk_evidence[(run.season_id, tree_id)] = run.risk.evidence(self.today, wet=wet)
            rejected_first = (
                self.draw(DRAW_REPORT_REJECTED, *stream) < self.sc.behavior.report_rejected_probability
            )
            if rejected_first:
                # A miskeyed scale reading (+10%), caught by the auditor and corrected.
                self.submit(run, tree, grams * 11 // 10, grade, run_id, reject=True)
            report_id = self.submit(run, tree, grams, grade, run_id, reject=False)
            self.send(seasons.functions.approveReport(report_id), "auditor")
            run.approved += 1
            beneficiary = run.beneficiaries[tree_id]
            if spec.fee_wei and beneficiary != "producer" and tree_id not in run.paid:
                # ShareForfeited: the beneficiary's share went to the producer (ADR-0013).
                share = grams * spec.beneficiary_share_bps // BPS
                self.records["forfeits"].append([run.season_id, tree_id, share])
            lot_id = self.read(seasons.functions.getReport(report_id))[8]
            if lot_id:
                spec_onchain = self.read(self.c["CitrusHarvestToken"].functions.lotSpec(lot_id))
                self.lots[lot_id] = {
                    "crop": spec_onchain[0],
                    "grade": spec_onchain[1],
                    "expiry": spec_onchain[5],
                    "spec": list(spec_onchain),  # the lot's identity, whatever id the chain gave it
                    "year": spec.marketing_year,  # the lot's own season, never a later one
                }
                touched.add((run.beneficiaries[tree_id], lot_id))
                touched.add(("producer", lot_id))
            self.records["harvests"].append(
                [run.season_id, tree_id, self.today, grams, grade, int(rejected_first)]
            )
        for account, lot_id in sorted(touched):
            self.claim_and_allocate(account, lot_id)
        if todays:
            self.log(f"gün {self.today}: {crop.code} {len(todays)} ağaç hasat edildi")

    def postpone(self, run: SeasonRun, tree_id: int) -> bool:
        """Rain day (M6.2): the producer moves the tree to the next day with capacity, as the contract
        allows for weather (`producerSetHarvestDay`). False if the window has no such day left."""
        spec = run.spec
        later = next(
            (
                d
                for d in range(self.today + 1, spec.window_end_day + 1)
                if run.planned_per_day[d] < spec.daily_capacity
            ),
            None,
        )
        if later is None:
            return False
        seasons = self.c["CitrusSeasonManager"]
        self.send(seasons.functions.producerSetHarvestDay(run.season_id, tree_id, later), "producer")
        run.planned_per_day[run.harvest_day[tree_id]] -= 1
        run.planned_per_day[later] += 1
        run.harvest_day[tree_id] = later
        self.records["postponements"].append([run.season_id, tree_id, self.today, later])
        return True

    def submit(
        self, run: SeasonRun, tree: TreeSpec, grams: int, grade: int, run_id: int, *, reject: bool
    ) -> int:
        seasons = self.c["CitrusSeasonManager"]
        self.report_seq += 1
        payload = {
            "simulation_run": run_id,
            "seed": self.sc.seed,
            "scenario": self.sc.name,
            "season_id": run.season_id,
            "tree_id": tree.tree_id,
            "day": self.today,
            "grams": grams,
            "grade": grade,
            "weather": round(run.weather, 6),
            "slip": f"S{run_id}-{self.report_seq:05d}",
        }
        if (risk := self.risk_evidence.get((run.season_id, tree.tree_id))) is not None:
            payload["harvest_risk"] = risk
        report_hash = evidence_hash(payload)
        with session_scope(self.engine) as s:
            s.merge(
                ReportEvidence(
                    report_hash=report_hash, payload=payload, created_by=self.addr["producer"].lower()
                )
            )
        self.send(
            seasons.functions.submitReport(
                run.season_id, tree.tree_id, grams, grade, bytes.fromhex(report_hash[2:])
            ),
            "producer",
        )
        report_id = self.read(seasons.functions.reportCount())
        if reject:
            reason = Web3.keccak(text="tartı kaydı düzeltildi")
            self.send(seasons.functions.rejectReport(report_id, reason), "auditor")
        return report_id

    def claim_and_allocate(self, account: str, lot_id: int) -> None:
        seasons = self.c["CitrusSeasonManager"]
        key = (account, lot_id)
        if account != "producer" and key not in self.no_claim:
            index = next(a.index for a in self.sc.actors if a.key == account)
            crop, grade, location, week, storage, _ = self.lots[lot_id]["spec"]
            draw = self.draw(DRAW_NO_CLAIM, index, crop, grade, location, week, storage)
            self.no_claim[key] = draw < self.sc.behavior.no_claim_probability
        if self.no_claim.get(key):
            return
        grams = self.read(seasons.functions.claimable(lot_id, self.addr[account]))
        if grams == 0:
            return
        self.send(seasons.functions.claim(lot_id, self.addr[account]), account)
        self.claimed_grams += grams
        b = self.sc.behavior
        to_hal = math.floor(grams * b.sell_to_hal_share)
        to_market = math.floor(grams * b.list_on_market_share)
        self.kept[key] += grams - to_hal - to_market
        if self.exchange is not None:
            # M7.6.4: part of the Hal share is offered on the exchange first.
            offered = self.exchange.holder_share(to_hal, lot_id)
            to_hal -= offered
            self.exchange.offer(account, lot_id, offered)
        self.enqueue_hal(key, to_hal)
        if to_market > 0:
            lot = self.lots[lot_id]
            price = math.floor(self.ref_price(lot["crop"], lot["grade"], self.today) * b.listing_markup)
            self.send(
                self.c["CitrusMarketplace"].functions.list(
                    ASSET_HARVEST, lot_id, to_market, price, lot["expiry"]
                ),
                account,
            )
            self.records["listings"].append([self.today, account, lot_id, to_market, price])

    # ------------------------------------------------------------------ markets

    def update_hal_prices(self) -> None:
        """Weekly reference prices for crops being harvested or still in stock.

        With a `feeder` actor (M5): the feeder signs today's price per grade, backed by evidence
        (the real hal.gov.tr week or the model), relays it to the feed, and syncs the Hal to it. The
        price setter only sets limit and slope when a crop's marketing year reaches the Hal.
        Without one (M4 scenarios): the price setter writes the reference directly.
        """
        hal = self.c["HalBuyer"]
        active = {
            r.spec.crop_id: r.spec.marketing_year for r in self.seasons if r.started and not r.finalized
        }
        for lot in sorted(self.lots.values(), key=lambda v: v["year"], reverse=True):
            if lot["expiry"] >= self.today:
                active.setdefault(lot["crop"], lot["year"])
        for crop_id, year in sorted(active.items()):
            crop = self.sc.crop(crop_id)
            limit = model.hal_daily_limit_grams(self.sc, crop, self.trees, year)
            prices = {grade: self.ref_price(crop_id, grade, self.today) for grade in model.GRADES}
            if self.feeder is None or self.hal_configured.get(crop_id) != (year, limit):
                for grade in model.GRADES:
                    self.send(
                        hal.functions.configureProduct(
                            crop_id, grade, prices[grade], limit, self.sc.hal.slope_bps
                        ),
                        "admin",
                    )
                self.hal_configured[crop_id] = (year, limit)
            if self.feeder is None or self.feed_day.get(crop_id) == self.today:
                continue  # the feed takes one report per crop and grade per day
            self.feed_day[crop_id] = self.today
            source_hash = self.feeder.store_evidence(self.price_evidence(crop, self.today, prices))
            for grade in model.GRADES:
                report = Report(crop_id, grade, self.today, prices[grade], source_hash)
                # The simulated feeder lets the admin write jumps over the deviation limit, so a run
                # never stalls; how often is reported (`feed_paths`), off the summary hash.
                path = self.feeder.publish(report, admin_reason="simulation: automatic")
                self.feed_paths[path] += 1
                self.feeder.sync_hal(crop_id, grade)
                self.records["feed_reports"].append([self.today, crop_id, grade, prices[grade], path])
        if self.feeder is not None:
            self.tx_count += self.feeder.tx_count - self.feeder_txs_seen
            self.feeder_txs_seen = self.feeder.tx_count
        self.records["hal_price_days"].append(self.today)

    def budget_year_due(self, day: int) -> int | None:
        """The calendar's marketing year on `day` if its yearly Hal budget is not topped up yet."""
        year = marketing_year_of_day(self.sc, day)[0]
        if self.sc.hal.yearly_budget_wei is None or year in self.hal_refilled:
            return None
        return year

    def refill_hal(self, marketing_year: int) -> None:
        """M6.3: once per marketing year, on its first simulated day, the admin tops the Hal up to its
        yearly budget with an explicit "hal budget" mint (design doc §4.10), so one year's harvest
        cannot starve the next. The year comes from the calendar, never from a scheduled season."""
        target = self.sc.hal.yearly_budget_wei
        if target is None or marketing_year in self.hal_refilled:
            return
        self.hal_refilled.add(marketing_year)
        hal = self.c["HalBuyer"]
        top_up = target - self.read(hal.functions.budget())
        if top_up > 0:
            self.send(self.c["MockSIM"].functions.mint(hal.address, top_up, "hal budget"), "admin")
            self.records["hal_refills"].append([self.today, marketing_year, str(top_up)])
            self.log(f"Hal bütçesi {marketing_year}: +{top_up // WEI_PER_SIM} SIM")

    def operations(self) -> dict[str, Any]:
        """Operational measures of the run so far (operations.py). Not part of the summary hash."""
        return operations.build(
            seasons={
                "planned": len(self.seasons),
                "opened": sum(1 for r in self.seasons if r.season_id),
                "started": sum(1 for r in self.seasons if r.started),
                "finalized": sum(1 for r in self.seasons if r.finalized),
            },
            harvested=sum(r[3] for r in self.records["harvests"]),
            claimed=self.claimed_grams,
            hal_sold=sum(r[3] for r in self.records["hal_sales"]),
            hal_unsold=self.hal_unsold,
            expired_waiting=self.expired_waiting,
            expired_other=self.expired_other,
            kept_consumed=self.kept_consumed,
            waits=self.hal_waits,
        )

    def outcome(self) -> dict[str, Any]:
        """What each investor ended with (policy comparison, M6.3). Not part of the summary hash."""
        start = {a.key: a.sim_genesis_wei for a in self.sc.actors}
        investors = {k: self.sim_balance(k) - start[k] for k in self.investors}
        hal_by_account: dict[str, int] = defaultdict(int)
        hal_grams: dict[str, int] = defaultdict(int)
        for _, account, _, grams, total in self.records["hal_sales"]:
            hal_by_account[account] += total
            hal_grams[account] += grams
        crop_of = {r.season_id: r.spec.crop_id for r in self.seasons}
        fees_paid: dict[str, int] = defaultdict(int)
        for _, owner, _, _, total in self.records.get("fee_payments", []):
            fees_paid[owner] += int(total)
        by_crop: dict[str, dict[str, int]] = {}
        for season_id, _, _, grams, grade, _ in self.records["harvests"]:
            code = self.sc.crop(crop_of[season_id]).code
            row = by_crop.setdefault(code, {"grams": 0, "a": 0, "b": 0, "c": 0})
            row["grams"] += grams
            row["abc"[grade - 1]] += grams
        return {
            "scenario": self.sc.name,
            "seed": self.sc.seed,
            "policy": self.sc.policy.model_dump(),
            "sale_order": self.sc.hal.sale_order or "key",
            "investor_sim_change_wei": {k: str(v) for k, v in investors.items()},
            "investors_total_wei": str(sum(investors.values())),
            "investor_hal_revenue_wei": str(sum(v for k, v in hal_by_account.items() if k in self.investors)),
            "hal_paid_wei": str(sum(hal_by_account.values())),
            # Who got the Hal's quota and at what price (sale order comparison).
            "hal_sales_by_account": {
                k: {"grams": hal_grams[k], "paid_wei": str(hal_by_account[k])} for k in sorted(hal_grams)
            },
            "harvested_grams": sum(r[3] for r in self.records["harvests"]),
            "wasted_grams": sum(r[3] for r in self.records["waste"]),
            "postponements": len(self.records["postponements"]),
            # M11: service fees paid per investor and shares forfeited (`.get`: no record without fees).
            "fees_paid_wei": {k: str(v) for k, v in sorted(fees_paid.items())},
            "fees_paid_total_wei": str(sum(fees_paid.values())),
            "forfeited_trees": len(self.records.get("forfeits", [])),
            "forfeited_grams": sum(r[2] for r in self.records.get("forfeits", [])),
            "by_crop": by_crop,
            "operations": self.operations(),
            # M11.5: who carries the risk under each agreement (citrus plan agreements).
            "agreement": self.sc.default_agreement.model_dump(),
            "producer_sim_change_wei": str(self.sim_balance("producer") - start["producer"]),
            "season_results": self.season_results(),
            "tree_value": self.tree_value(),
            "equivalent_fee": self.equivalent_fee(),
        }

    def season_results(self) -> list[dict[str, Any]]:
        """Per season, what the agreement split was worth at the Hal reference of each harvest day:
        the investors' (beneficiary) share and the producer's (its own trees, its share and every
        forfeited share), and the fees. Selling, waiting and waste are measured elsewhere."""
        runs = {r.season_id: r for r in self.seasons if r.season_id}
        fees: dict[int, int] = defaultdict(int)
        for season_id, _, _, _, total in self.records.get("fee_payments", []):
            fees[season_id] += int(total)
        out: dict[int, dict[str, Any]] = {}
        for season_id, run in runs.items():
            investor_trees = sum(1 for t in run.trees if run.beneficiaries.get(t, "producer") != "producer")
            out[season_id] = {
                "season_id": season_id,
                "crop": self.sc.crop(run.spec.crop_id).code,
                "marketing_year": run.spec.marketing_year,
                "trees": len(run.trees),
                "investor_trees": investor_trees,
                "beneficiary_value_wei": 0,
                "producer_value_wei": 0,
                "fees_wei": fees[season_id],
                "forfeited_trees": 0,
            }
        for season_id, tree_id, day, grams, grade, _ in self.records.get("harvests", []):
            run, row = runs[season_id], out[season_id]
            spec = run.spec
            price = self.ref_price(spec.crop_id, grade, day)
            owner = run.beneficiaries[tree_id]
            if owner == "producer":
                row["producer_value_wei"] += grams * price
            elif spec.fee_wei and tree_id not in run.paid:
                row["producer_value_wei"] += grams * price
                row["forfeited_trees"] += 1
            else:
                share = grams * spec.beneficiary_share_bps // BPS
                row["beneficiary_value_wei"] += share * price
                row["producer_value_wei"] += (grams - share) * price
        return [
            {
                k: str(v) if k.endswith("_wei") else v
                for k, v in sorted(out[s].items(), key=lambda kv: kv[0] != "season_id")
            }
            for s in sorted(out)
        ]

    def tree_value(self) -> dict[str, dict[str, Any]]:
        """Day-0 tree values (ADR-0008) next to the list price and what trees sold for, per crop."""
        spec = self.sc.valuation
        if spec is None:
            return {}
        sales: dict[int, list[int]] = defaultdict(list)
        for tree_id, _, price in self.records.get("tree_sales", []):
            sales[self.tree_by_id[tree_id].crop_id].append(int(price))
        out = {}
        for row, trees in self.valuation_values:
            if row["as_of_day"] != 0:
                continue
            crop = self.sc.crop(row["crop_id"])
            pv = [
                valuation.present_value(valuation.flows_of(t["flows"]), 0, spec.discount_rate) for t in trees
            ]
            sold = sales[crop.id]
            out[crop.code] = {
                "value_per_kg": float(row["value_per_kg"]),
                "mean_value_wei": str(sum(pv) // len(pv)) if pv else None,
                "list_price_wei": str(crop.list_price_sim * WEI_PER_SIM),
                "mean_sale_wei": str(sum(sold) // len(sold)) if sold else None,
                "trees_sold": len(sold),
            }
        return out

    def equivalent_fee(self) -> dict[str, dict[str, Any]]:
        """Research note §3.4: the per-tree fee with the same expected value as the harvest share it
        replaces, fee* = (bps - bps_ref) / 10000 x E[g] x v_kg per crop: what the beneficiary gains
        in share (all 30% for a fixed fee, 15% for an 85% hybrid, nothing for the share itself), with
        E[g] the crop's mean expected harvest in its first season and v_kg the day-0 value per kg."""
        out = {}
        for row, _ in self.valuation_values:
            if row["as_of_day"] != 0:
                continue
            crop = self.sc.crop(row["crop_id"])
            trees = [t for t in self.trees if t.crop_id == crop.id]
            expected = sum(model.expected_tree_grams(t, row["marketing_year"]) for t in trees) / len(trees)
            per_kg = float(row["value_per_kg"])
            terms = self.agreement_for(crop.id, row["marketing_year"])
            fee = (terms.beneficiary_share_bps - REFERENCE_SHARE_BPS) / BPS * expected / 1000 * per_kg
            out[crop.code] = {
                "reference_share_bps": REFERENCE_SHARE_BPS,
                "expected_kg": round(expected / 1000, 3),
                "value_per_kg": per_kg,
                "fee_sim": round(fee, 2),
                "scenario_fee_sim": terms.fixed_fee_sim or 0,
            }
        return out

    def price_evidence(self, crop: CropSpecV2, day: int, prices: dict[int, int]) -> dict[str, Any]:
        """What a feed report stands on (`real.price_evidence`), from the rows read at plan time."""
        return real.price_evidence(
            self.sc,
            crop,
            day,
            prices,
            self.price_source[crop.id][day],
            self.price_week.get(crop.id, {}).get(day),
            self.price_rows.get(crop.id, {}),
        )

    def sell_to_hal(self) -> None:
        hal = self.c["HalBuyer"]
        for account, lot_id in self.hal_order():
            key = (account, lot_id)
            grams = self.hal_queue[key]
            lot = self.lots[lot_id]
            if grams <= 0 or lot["expiry"] < self.today:
                continue
            product = self.read(hal.functions.product(lot["crop"], lot["grade"]))
            if product[1] == 0:
                self.hal_block[key] = "not_buying"
                continue  # Hal not buying this product yet
            room = self.read(hal.functions.remainingToday(lot["crop"], lot["grade"]))
            wanted = min(grams, self.balance(account, lot_id))
            amount = min(wanted, room)
            if amount < wanted:
                self.hal_block[key] = "quota"
            if amount <= 0:
                continue
            total = self.read(hal.functions.quote(lot_id, amount))
            budget = self.read(hal.functions.budget())
            if total > budget:
                # Sell what the budget still pays for instead of nothing; the rest waits in the queue.
                self.hal_block[key] = "budget"
                amount = self.grams_within_budget(lot_id, amount, budget)
                if amount <= 0:
                    continue
                total = self.read(hal.functions.quote(lot_id, amount))
            self.send(hal.functions.sellToHal(lot_id, amount, total * 99 // 100 // amount), account)
            self.hal_queue[key] -= amount
            self.records["hal_sales"].append([self.today, account, lot_id, amount, total])
            self.hal_waits.append((self.today - self.queued_since[key][0], amount))

    def enqueue_hal(self, key: tuple[str, int], grams: int) -> None:
        if grams > 0 and self.hal_queue[key] <= 0:
            self.queue_seq += 1
            self.queued_since[key] = (self.today, self.queue_seq)
        self.hal_queue[key] += grams

    def hal_order(self) -> list[tuple[str, int]]:
        """Today's order of the sellers waiting for the Hal (`hal.sale_order`)."""
        waiting = [k for k, g in self.hal_queue.items() if g > 0]
        return seller_order(
            waiting, self.queued_since, self.sc.hal.sale_order or "key", self.sc.seed, self.today
        )

    def grams_within_budget(self, lot_id: int, grams: int, budget: int) -> int:
        """The most grams (<= `grams`) whose Hal quote fits `budget`: a binary search on the
        contract's own `quote` (it grows with the amount), so rounding matches the sale exactly."""
        quote = self.c["HalBuyer"].functions.quote
        lo, hi = 0, grams  # quote(lo) fits, quote(hi) does not
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.read(quote(lot_id, mid)) <= budget:
                lo = mid
            else:
                hi = mid
        return lo

    def active_listings(self, wanted: Callable[[int, int], bool]) -> Iterator[tuple[int, Any]]:
        """Active listings whose (asset type, token id) `wanted` accepts, in id order.

        Reads each listing from the chain, but skips the ones known to be closed (filled or
        cancelled: never active again) and, without a call, the ones whose kind `wanted` rejects
        (a listing's asset and token never change). Same listings as reading every one."""
        market = self.c["CitrusMarketplace"]
        for listing_id in range(1, self.read(market.functions.listingCount()) + 1):
            if listing_id in self.closed_listings:
                continue
            kind = self.listing_kind.get(listing_id)
            if kind is not None and not wanted(*kind):
                continue
            listing = self.read(market.functions.getListing(listing_id))
            self.listing_kind[listing_id] = (listing[1], listing[2])
            if not listing[5]:
                self.closed_listings.add(listing_id)
                continue
            if wanted(listing[1], listing[2]):
                yield listing_id, listing

    def trader_buys(self) -> None:
        market = self.c["CitrusMarketplace"]

        def buyable(asset_type: int, lot_id: int) -> bool:
            return (
                asset_type == ASSET_HARVEST
                and lot_id in self.lots
                and self.lots[lot_id]["expiry"] >= self.today
            )

        for listing_id, (seller, _, lot_id, remaining, price, *_) in self.active_listings(buyable):
            lot = self.lots[lot_id]
            if price > self.ref_price(lot["crop"], lot["grade"], self.today) * TRADER_PRICE_TOLERANCE:
                continue
            available = min(
                remaining, self.read(self.c["CitrusHarvestToken"].functions.balanceOf(seller, lot_id))
            )
            amount = min(math.floor(available * TRADER_MAX_SHARE), self.sim_balance("buyer") // price)
            if amount <= 0:
                continue
            self.send(market.functions.buy(listing_id, amount, price, 0), "buyer")
            self.enqueue_hal(("buyer", lot_id), amount)  # the trader resells to the Hal
            self.records["trades"].append([self.today, listing_id, amount, price])

    def clear_expired(self) -> None:
        """Expired stock can only be burned: sellers cancel their listings and throw it away."""
        market, harvest = self.c["CitrusMarketplace"], self.c["CitrusHarvestToken"]
        expired = sorted(
            lot for lot, v in self.lots.items() if v["expiry"] < self.today and lot not in self.cleaned_lots
        )
        if not expired:
            return
        gone = set(expired)
        for listing_id, (seller, *_) in self.active_listings(
            lambda asset_type, lot_id: asset_type == ASSET_HARVEST and lot_id in gone
        ):
            self.send(market.functions.cancel(listing_id), self.actor_of(seller))
        for lot_id in expired:
            for key in sorted(self.addr):
                grams = self.balance(key, lot_id)
                if grams > 0:
                    self.send(harvest.functions.burn(self.addr[key], lot_id, grams), key)
                    self.records["waste"].append([self.today, key, lot_id, grams])
                    # What is left splits into the Hal queue's part, the kept share, then unsold
                    # listings (the trader's buys come out of listings, Hal sales out of the queue).
                    waiting = min(grams, self.hal_queue.get((key, lot_id), 0))
                    if waiting > 0:
                        self.hal_unsold[self.hal_block.get((key, lot_id), "other")] += waiting
                    kept = min(grams - waiting, self.kept.get((key, lot_id), 0))
                    self.expired_waiting += waiting
                    self.kept_consumed += kept
                    self.expired_other += grams - waiting - kept
            self.cleaned_lots.add(lot_id)

    def finalize(self, run: SeasonRun) -> None:
        self.send(self.c["CitrusSeasonManager"].functions.finalizeSeason(run.season_id), "admin")
        run.finalized = True
        self.track(run)

    def track(self, run: SeasonRun) -> None:
        """M6.4: once a season is over, what each window day really brought (never before)."""
        if run.recommendation is None or run.risk is None:
            return
        spec = run.spec
        days = list(range(spec.window_start_day, spec.window_end_day + 1))
        values = track.realized_values(run.risk.real, track.price_matrix(self.prices[spec.crop_id], days))
        with session_scope(self.engine) as s:
            row = s.get(HarvestRecommendation, (spec.crop_id, spec.marketing_year))
            if row is not None:
                row.realized = [[d, round(float(v), 6)] for d, v in zip(days, values, strict=True)]
                row.realized_at = datetime.now(UTC)

    def check_complete(self) -> None:
        """A full run must have done every job of the scenario. Consistent books do not prove that:
        a season whose trees were never harvested balances perfectly."""
        seasons = self.c["CitrusSeasonManager"]
        problems = []
        for r in self.seasons:
            name = f"{self.sc.crop(r.spec.crop_id).code} {r.spec.marketing_year}"
            if not r.season_id:
                problems.append(f"{name}: never opened")
                continue
            season = self.read(seasons.functions.getSeason(r.season_id))
            state, tree_count, approved = season[1], season[2], season[5]
            if state != SEASON_FINALIZED:
                problems.append(f"{name} (season {r.season_id}): state {state}, not Finalized")
            if approved != tree_count or r.approved != len(r.trees):
                problems.append(
                    f"{name} (season {r.season_id}): {approved}/{tree_count} trees approved on chain, "
                    f"{r.approved}/{len(r.trees)} in the run"
                )
        if problems:
            raise SimulationError("incomplete run: " + "; ".join(problems))

    def preflight(self) -> None:
        """Everything the run relies on, checked before its first transaction, so an unsupported setup
        stops on a clean chain instead of leaving it half minted. The scenario itself (actors, ranges,
        calendars) is validated when it is loaded (`ScenarioV2`)."""
        c = self.c
        problems: list[str] = []
        # A freshly deployed, empty chain (deployed with SEED=false), its clock at day 0.
        state = {
            "SimClock.today": self.read(c["SimClock"].functions.today()),
            "CitrusSeasonManager.seasonCount": self.read(c["CitrusSeasonManager"].functions.seasonCount()),
            "CitrusMarketplace.listingCount": self.read(c["CitrusMarketplace"].functions.listingCount()),
            "MockSIM.totalSupply": self.read(c["MockSIM"].functions.totalSupply()),
            "CitrusTreeNFT.balanceOf(producer)": self.read(
                c["CitrusTreeNFT"].functions.balanceOf(self.addr["producer"])
            ),
        }
        not_empty = [f"{k}={v}" for k, v in state.items() if v != 0]
        if not_empty:
            raise SimulationError(
                "chain is not empty: deploy with SEED=false (dev-reset.ps1 -Scenario); "
                + ", ".join(not_empty)
            )
        unlocked = {a.lower() for a in self.w3.eth.accounts}
        for key, address in sorted(self.addr.items()):
            if address.lower() not in unlocked:
                problems.append(f"actor {key} ({address}) is not an unlocked Anvil account")
        roles = [
            ("admin", "SimClock", "CLOCK_KEEPER_ROLE"),
            ("admin", "MockSIM", "MINTER_ROLE"),
            ("admin", "CitrusTreeNFT", "MINTER_ROLE"),
            ("admin", "CitrusSeasonManager", "DEFAULT_ADMIN_ROLE"),
            ("admin", "HalBuyer", "PRICE_SETTER_ROLE"),
            ("producer", "CitrusSeasonManager", "PRODUCER_ROLE"),
            ("auditor", "CitrusSeasonManager", "AUDITOR_ROLE"),
        ]
        if self.feeder is not None:
            roles.append(("feeder", "CitrusPriceFeed", "FEEDER_ROLE"))
        for key, contract, role in roles:
            fns = c[contract].functions
            role_id = self.read(getattr(fns, role)())
            if not self.read(fns.hasRole(role_id, self.addr[key])):
                problems.append(f"{key} lacks {contract}.{role}")
        if self.exchange is not None:
            problems.extend(self.exchange.preflight())
        if problems:
            raise SimulationError("preflight failed: " + "; ".join(problems))

    # ------------------------------------------------------------------ main loop

    def run(self, *, until: int | None = None) -> RunResult:
        if until is not None and until < 0:
            raise SimulationError(f"until must be a SimClock day >= 0, got {until}")
        self.preflight()
        self.today = 0
        with session_scope(self.engine) as s:
            sim_run = SimulationRun(
                seed=self.sc.seed, params_hash="0x" + scenario_hash(self.sc), summary=None
            )
            s.add(sim_run)
            s.flush()
            run_id = sim_run.id
        self.seed_offchain()
        end = self.plan()
        last = min(end, until) if until is not None else end

        if self.exchange is not None:
            self.exchange.start()
        try:
            return self._run(run_id, end, last, until)
        finally:
            if self.exchange is not None:
                self.exchange.stop()

    def _run(self, run_id: int, end: int, last: int, until: int | None) -> RunResult:
        self.genesis()
        self.sell_trees()
        shock_days = {s.day for s in self.sc.exchange.shocks} if self.sc.exchange else set()
        for day in range(self.today, last + 1):
            opening = [r for r in self.seasons if r.season_id == 0 and r.open_day == day]
            deadline = [
                r for r in self.seasons if r.season_id and not r.started and day > r.spec.plan_deadline_day
            ]
            harvest_due = any(r.started and day in r.harvest_day.values() for r in self.seasons)
            budget_year = self.budget_year_due(day)
            hal_day = day % HAL_PRICE_PERIOD == 0 and any(r.started for r in self.seasons)
            trader_day = day % TRADER_PERIOD == 3 and bool(self.lots)
            hal_pending = any(g > 0 for g in self.hal_queue.values())
            expiring = any(v["expiry"] < day and lot not in self.cleaned_lots for lot, v in self.lots.items())
            exchange_day = self.exchange is not None and self.exchange.trades_on(day)
            shock = day in shock_days and any(r.started for r in self.seasons)
            finishing = [
                r
                for r in self.seasons
                if r.started
                and not r.finalized
                and day > r.spec.window_end_day
                and r.approved == len(r.trees)
            ]
            if not (
                opening
                or budget_year is not None
                or deadline
                or harvest_due
                or hal_day
                or trader_day
                or hal_pending
                or expiring
                or finishing
                or exchange_day
                or shock
            ):
                continue
            self.advance_to(day)
            if budget_year is not None:
                self.refill_hal(budget_year)
            for r in opening:
                self.open_season(r)
            for r in deadline:
                self.start_harvest(r)
                self.update_hal_prices()
            if hal_day or shock:
                self.update_hal_prices()
            # After starting today's seasons: their first harvest day may be today.
            harvesting = [r for r in self.seasons if r.started and day in r.harvest_day.values()]
            for r in harvesting:
                self.harvest(r, run_id)
            if exchange_day and self.exchange is not None:
                self.exchange.trade_day()
            self.sell_to_hal()
            if trader_day:
                self.trader_buys()
            self.clear_expired()
            for r in finishing:
                self.finalize(r)

        complete = until is None or until >= end
        if complete:
            self.check_complete()
        else:
            assert until is not None
            self.advance_to(until)  # the loop only moves the clock on days with work
        exchange_metrics = None
        if self.exchange is not None:
            self.exchange.finish()
            exchange_metrics = self.exchange.metrics()
        summary = {
            "scenario": self.sc.name,
            "seed": self.sc.seed,
            "scenario_hash": scenario_hash(self.sc),
            "data_hash": real.data_hash(self.data_parts) if self.data_parts else None,
            "final_day": self.today,
            "records": {k: v for k, v in sorted(self.records.items())},
            "totals": {
                "harvested_grams": sum(r[3] for r in self.records["harvests"]),
                "hal_grams": sum(r[3] for r in self.records["hal_sales"]),
                "hal_paid_wei": str(sum(r[4] for r in self.records["hal_sales"])),
                "wasted_grams": sum(r[3] for r in self.records["waste"]),
                "trees_sold": len(self.records["tree_sales"]),
                "seasons": len(self.seasons),
            },
        }
        if self.exchange is not None:
            summary["totals"]["exchange_grams"] = self.exchange.settled_grams()
        canonical = json.dumps(summary, sort_keys=True, separators=(",", ":"), default=str)
        summary_hash = hashlib.sha256(canonical.encode()).hexdigest()
        ops = self.operations()
        with session_scope(self.engine) as s:
            row = s.get(SimulationRun, run_id)
            assert row is not None
            row.summary = {
                "summary_hash": summary_hash,
                "data_hash": summary["data_hash"],
                "prices_mode": self.sc.prices.mode,
                "weather_mode": self.sc.weather.mode,
                "finished_at": datetime.now(UTC).isoformat(),
                "transactions": self.tx_count,
                **summary["totals"],
                "final_day": self.today,
                "requested_day": until,
                "complete": complete,
                "operations": ops,
                "price_fill": self.price_fill,
                "feed_paths": self.feed_paths,
            }
        return RunResult(
            run_id=run_id,
            seed=self.sc.seed,
            scenario_hash=summary["scenario_hash"],
            summary=summary,
            summary_hash=summary_hash,
            final_day=self.today,
            transactions=self.tx_count,
            requested_day=until,
            complete=complete,
            operations=ops,
            price_fill=self.price_fill,
            feed_paths=self.feed_paths,
            exchange=exchange_metrics,
        )
