"""M4/M5 definition of done, on a real chain: a scenario simulates end to end, the money and stock
reports stay consistent, projections match the chain, the same seed gives the same result, Hal
prices go through the signed feed, and real (here: synthetic stand-in) market data can be replayed."""

import json
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Engine, func, insert, select

from citrus.config import BACKEND_ROOT, Settings
from citrus.data.series import cpi_by_month
from citrus.data.specs import MarketSeriesSpec, PriceSourceSpec, WeatherSourceSpec
from citrus.db.models import (
    CpiMonthly,
    Crop,
    FeedEvidence,
    HalProduct,
    HalPurchase,
    HarvestRecommendation,
    HarvestRecommendationDay,
    HarvestReport,
    HarvestRiskDay,
    MarketPrice,
    PriceFeedReport,
    PriceObservation,
    ReportEvidence,
    Season,
    SimulationRun,
    TreeSeason,
    TreeValuation,
    ValuationBasis,
    WeatherDaily,
    WeatherHourly,
)
from citrus.db.session import session_scope
from citrus.domain import reports
from citrus.indexer.service import index_once
from citrus.indexer.verify import verify
from citrus.simulation.runner import TREE_BUY_PROBABILITY, RunResult, SimulationError, Simulator, keyed_draw
from citrus.simulation.scenario import (
    DRAW_NO_CLAIM,
    DRAW_NO_PLAN,
    DRAW_REPORT_REJECTED,
    DRAW_TREE_BUY,
    HarvestPolicySpec,
    HarvestRiskSpec,
    ValuationSpec,
    load_scenario_v2,
    marketing_year_of_day,
    marketing_year_start_day,
    season_schedule,
)
from tests.conftest import truncate_all
from tests.evidence import recompute_prices
from tests.integration.anvil import local_chain

pytestmark = pytest.mark.integration

SCENARIO = load_scenario_v2(BACKEND_ROOT / "tests" / "fixtures" / "scenario-small.yaml")

# Pinned before M6.2: scenarios without `harvest_risk` must keep simulating bit for bit the same.
PINNED_SMALL_SUMMARY = "0bbc56b291e340b44cb9468833518012202bbd5f42f530102e094f7553b864aa"
PINNED_REPLAY_SUMMARY = "c5300d7df152d9d944c4cad4c26404347fdbff7ce73c25613ad2985492eec31c"


FIRST_RUN_STOCK: list[reports.StockRow] = []  # the chain's stock books after `first_run`


@pytest.fixture(scope="module")
def first_run(engine: Engine, settings: Settings) -> Iterator[RunResult]:
    truncate_all(engine)
    with local_chain(8547, settings, seed=False) as lc:
        result = Simulator(lc.registry, engine, SCENARIO, log=lambda _: None).run()
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            money = reports.money_supply(s, lc.registry.deployment.addresses["HalBuyer"].lower())
            stock = reports.stock(s)
            assert all(c.ok for c in money.checks), money.checks
            assert all(c.ok for c in stock.checks), stock.checks
            FIRST_RUN_STOCK.append(stock.total)
            assert [x.state for x in s.scalars(select(Season))] == ["Finalized"] * 3
            assert s.scalar(select(func.count()).select_from(TreeSeason)) == 4 + 6 + 6
            assert (s.scalar(select(func.count()).select_from(HalPurchase)) or 0) > 0
            approved = (
                select(func.count()).select_from(HarvestReport).where(HarvestReport.status == "Approved")
            )
            assert s.scalar(approved) == 16
            # M5: the Hal's references came through the signed feed.
            assert (s.scalar(select(func.count()).select_from(PriceFeedReport)) or 0) > 0
            synced = [p.ref_source_hash for p in s.scalars(select(HalProduct))]
            assert synced and all(h is not None for h in synced)
            assert all(s.get(FeedEvidence, h) is not None for h in synced)
            row = s.get(SimulationRun, result.run_id)
            assert row is not None and row.summary is not None
            assert row.summary["summary_hash"] == result.summary_hash
        yield result


def test_scenario_runs_end_to_end_with_consistent_reports(first_run: RunResult) -> None:
    assert first_run.complete and first_run.requested_day is None
    totals = first_run.summary["totals"]
    assert totals["seasons"] == 3
    assert totals["harvested_grams"] > 0
    assert totals["hal_grams"] > 0


def test_run_reports_operational_measures(first_run: RunResult, engine: Engine) -> None:
    """The operational report agrees with the hashed totals and the chain's stock books."""
    ops, totals = first_run.operations, first_run.summary["totals"]
    assert ops["seasons"] == {"planned": 3, "opened": 3, "started": 3, "finalized": 3}
    hal, loss = ops["hal"], ops["losses"]
    assert hal["sold_grams"] == totals["hal_grams"]
    assert hal["wait_days"]["mean"] is not None and hal["wait_days"]["max"] >= hal["wait_days"]["p90"] >= 0
    assert loss["harvested_grams"] == totals["harvested_grams"]
    expired = loss["expired_waiting_for_hal_grams"] + loss["expired_other_grams"]
    assert expired + ops["consumed"]["kept_grams"] == totals["wasted_grams"]  # all burned at expiry
    assert ops["consumed"]["kept_grams"] > 0
    assert sum(hal["unsold_grams"].values()) == loss["expired_waiting_for_hal_grams"]
    # The same amounts as the indexed chain's stock books.
    [books] = FIRST_RUN_STOCK
    assert books.approved == loss["harvested_grams"]
    assert books.claimable + books.lost == loss["unclaimed_grams"]
    assert books.wasted == expired + ops["consumed"]["kept_grams"]  # the chain calls the kept share waste
    assert books.consumed == hal["sold_grams"]
    with session_scope(engine) as s:
        row = s.get(SimulationRun, first_run.run_id)
        assert row is not None and row.summary is not None
        assert row.summary["operations"] == ops


def test_feed_reports_count_the_admin_path_off_the_hash(first_run: RunResult, engine: Engine) -> None:
    """The simulated feeder may let the admin write a jump over the deviation limit; the run reports
    how often, and the count agrees with the hashed records and the indexed chain."""
    paths = [r[4] for r in first_run.summary["records"]["feed_reports"]]
    assert first_run.feed_paths == {"submit": paths.count("submit"), "admin": paths.count("admin")}
    assert sum(first_run.feed_paths.values()) == len(paths) > 0
    assert "feed_paths" not in json.dumps(first_run.summary)
    with session_scope(engine) as s:
        reports_on_chain = list(s.scalars(select(PriceFeedReport)))
        row = s.get(SimulationRun, first_run.run_id)
    assert len(reports_on_chain) == len(paths)
    assert sum(r.admin_override for r in reports_on_chain) == first_run.feed_paths["admin"]
    assert row is not None and row.summary is not None and row.summary["feed_paths"] == first_run.feed_paths


def test_summary_is_unchanged_since_m5(first_run: RunResult) -> None:
    assert first_run.summary_hash == PINNED_SMALL_SUMMARY


def test_same_seed_gives_the_same_summary(first_run: RunResult, engine: Engine, settings: Settings) -> None:
    truncate_all(engine)
    with local_chain(8548, settings, seed=False) as lc:
        second = Simulator(lc.registry, engine, SCENARIO, log=lambda _: None).run()
    assert second.summary_hash == first_run.summary_hash
    assert second.summary["totals"] == first_run.summary["totals"]


def test_refuses_a_chain_that_is_not_empty(engine: Engine, settings: Settings) -> None:
    truncate_all(engine)
    with local_chain(8549, settings, seed=True) as lc, pytest.raises(SimulationError, match="not empty"):
        Simulator(lc.registry, engine, SCENARIO, log=lambda _: None).run()


def _synthetic_market(engine: Engine, *, weather: bool = True, first: date = date(2024, 9, 2)) -> None:
    """Weekly PORTAKAL and NAR rows (`first` - Aug 2026), constant CPI, and two seasons of weather."""
    with session_scope(engine) as s:
        m = date(first.year, 1, 1)
        while m <= date(2026, 12, 1):
            s.add(CpiMonthly(month=m, index=Decimal(100), source="test"))
            m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        d, i = first, 0
        while d <= date(2026, 8, 31):
            in_orange = d.month in (11, 12, 1, 2, 3, 4)
            in_nar = d.month in (9, 10, 11, 12)
            for product, active, base in (("PORTAKAL", in_orange, 20), ("NAR", in_nar, 30)):
                s.add(
                    MarketPrice(
                        source="halgov",
                        trade_date=d,
                        product=product,
                        variety="X",
                        kind="conventional",
                        unit="Kg",
                        avg_price=Decimal(base + i % 4),
                        volume=Decimal(60_000 if active else 500),
                        raw_file="synthetic",
                    )
                )
            d += timedelta(days=7)
            i += 1
        d = date(2019, 10, 1)
        while weather and d <= date(2022, 3, 31):
            s.add(
                WeatherDaily(
                    location="kumluca",
                    day=d,
                    tmax=Decimal(36 if (d.month, d.day) == (5, 2) else 22),
                    tmin=Decimal(-1 if (d.month, d.day) == (1, 20) else 8),
                    precipitation=Decimal(2),
                    et0=Decimal(2),
                    source="test",
                )
            )
            d += timedelta(days=1)


FROST_NIGHT = date(2024, 12, 20)  # inside the 2026/27 Washington window (it replays 2024/25)
RAIN_DAYS = {date(2024, 11, d) for d in range(1, 8)}  # the window's first week


def _synthetic_weather(engine: Engine) -> None:
    """Mild daily and hourly weather 2018/19-2025/26, one hard frost night and a rainy first week."""
    daily, hourly = [], []
    d = date(2018, 9, 1)
    while d <= date(2026, 8, 31):
        frost = d == FROST_NIGHT
        daily.append(
            {
                "location": "kumluca",
                "day": d,
                "tmax": Decimal(22),
                "tmin": Decimal(-5 if frost else 8),
                "precipitation": Decimal(10 if d in RAIN_DAYS else 0),
                "et0": Decimal(2),
                "source": "test",
            }
        )
        for h in range(24):
            t = -5 if frost and 2 <= h <= 6 else 12
            ts = datetime(d.year, d.month, d.day, h) - timedelta(hours=3)
            hourly.append({"location": "kumluca", "ts": ts, "temperature": Decimal(t), "source": "test"})
        d += timedelta(days=1)
    with session_scope(engine) as s:
        s.execute(insert(WeatherDaily), daily)
        for i in range(0, len(hourly), 10_000):
            s.execute(insert(WeatherHourly), hourly[i : i + 10_000])


def test_harvest_risk_makes_the_day_matter(engine: Engine, settings: Settings) -> None:
    truncate_all(engine)
    _synthetic_market(engine, weather=False)
    _synthetic_weather(engine)
    series = {"WASHINGTON": ("PORTAKAL",), "POMEGRANATE": ("NAR",)}
    crops = [
        c.model_copy(update={"market_series": MarketSeriesSpec(products=series[c.code])})
        for c in SCENARIO.crops
    ]
    scenario = SCENARIO.model_copy(
        update={
            "crops": crops,
            "prices": PriceSourceSpec(mode="replay", replay_start=date(2024, 9, 1)),
            "weather": WeatherSourceSpec(mode="dates"),
            "harvest_risk": HarvestRiskSpec(crops={"WASHINGTON": "orange", "POMEGRANATE": "pomegranate"}),
        }
    )
    with local_chain(8553, settings, seed=False) as lc:
        result = Simulator(lc.registry, engine, scenario, log=lambda _: None).run()
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            money = reports.money_supply(s, lc.registry.deployment.addresses["HalBuyer"].lower())
            stock = reports.stock(s)
            assert all(c.ok for c in money.checks) and all(c.ok for c in stock.checks)
            assert [x.state for x in s.scalars(select(Season))] == ["Finalized"] * 3
            windows = (90 - 14 + 1) + 2 * (152 - 61 + 1)
            assert s.scalar(select(func.count()).select_from(HarvestRiskDay)) == windows
            evidence = [e.payload for e in s.scalars(select(ReportEvidence)) if "harvest_risk" in e.payload]
            washington_2026 = [
                e for e in evidence if e["harvest_risk"]["profile"] == "orange" and e["day"] <= 152
            ]
            assert washington_2026
            for e in washington_2026:
                when = date(2024, 9, 1) + timedelta(days=e["day"])
                assert when not in RAIN_DAYS or e["harvest_risk"]["wet_harvest"]
                survival = e["harvest_risk"]["survival"]
                assert (survival < 0.9) == (when >= FROST_NIGHT), (when, survival)
            # Rain on the window's first week moved trees through the contract's weather path.
            assert result.summary["records"]["postponements"]
    assert result.summary_hash != PINNED_REPLAY_SUMMARY


def test_replay_mode_uses_real_prices_and_weather(engine: Engine, settings: Settings) -> None:
    truncate_all(engine)
    _synthetic_market(engine)
    series = {"WASHINGTON": ("PORTAKAL",), "POMEGRANATE": ("NAR",)}
    # A display-only mapping note: shown with the prices, never part of the scenario's hash.
    note = {"WASHINGTON": "Washington için ulusal portakal fiyatı kullanılıyor.", "POMEGRANATE": None}
    crops = [
        c.model_copy(
            update={"market_series": MarketSeriesSpec(products=series[c.code]), "market_note": note[c.code]}
        )
        for c in SCENARIO.crops
    ]
    scenario = SCENARIO.model_copy(
        update={
            "crops": crops,
            "prices": PriceSourceSpec(mode="replay", replay_start=date(2024, 9, 1)),
            "weather": WeatherSourceSpec(mode="replay", years=(2020, 2021)),
        }
    )
    with local_chain(8552, settings, seed=False) as lc:
        result = Simulator(lc.registry, engine, scenario, log=lambda _: None).run()
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            money = reports.money_supply(s, lc.registry.deployment.addresses["HalBuyer"].lower())
            stock = reports.stock(s)
            assert all(c.ok for c in money.checks) and all(c.ok for c in stock.checks)
            sources = set(s.scalars(select(PriceObservation.source).distinct()))
            assert sources == {"halgov", "model-fill"}
            # Every day knows the real date it replays (the as-of anchor of the price forecast).
            replayed = s.execute(select(PriceObservation.day, PriceObservation.real_date)).all()
            assert replayed and all(r == date(2024, 9, 1) + timedelta(days=d) for d, r in replayed)
            real_evidence = [e for e in s.scalars(select(FeedEvidence)) if e.payload["kind"] == "halgov"]
            assert real_evidence and all(e.payload["rows"] for e in real_evidence)
            # Every published real price follows from its evidence rows, the CPI and the grade factors.
            cpi = cpi_by_month(s)
            for e in real_evidence:
                assert e.payload["prices_wei_per_gram"] == recompute_prices(e.payload, cpi, scenario)
            # Which market each crop's prices stand for reaches the crops table (and so /crops).
            rows = {c.code: (c.market_source, c.market_note) for c in s.scalars(select(Crop))}
            assert rows == {
                "WASHINGTON": ("hal.gov.tr ulusal ortalaması: PORTAKAL (tüm çeşitler)", note["WASHINGTON"]),
                "POMEGRANATE": ("hal.gov.tr ulusal ortalaması: NAR (tüm çeşitler)", None),
            }
    assert result.summary["data_hash"] is not None
    assert result.summary["totals"]["seasons"] == 3
    assert result.summary_hash == PINNED_REPLAY_SUMMARY
    # How much rests on observations: reported per crop, but not part of the summary hash.
    assert "price_fill" not in json.dumps(result.summary)
    assert set(result.price_fill) == {"WASHINGTON", "POMEGRANATE"}
    assert result.price_fill["POMEGRANATE"]["filled_weeks"] > 0


def test_optimizer_splits_trees_and_the_hal_is_refilled_every_year(
    engine: Engine, settings: Settings
) -> None:
    truncate_all(engine)
    _synthetic_market(engine, weather=False, first=date(2021, 9, 6))  # price years 2021-2023 before play
    _synthetic_weather(engine)
    series = {"WASHINGTON": ("PORTAKAL",), "POMEGRANATE": ("NAR",)}
    crops = [
        c.model_copy(update={"market_series": MarketSeriesSpec(products=series[c.code])})
        for c in SCENARIO.crops
    ]
    yearly = SCENARIO.hal.budget_sim + 1_000
    scenario = SCENARIO.model_copy(
        update={
            "crops": crops,
            "prices": PriceSourceSpec(mode="replay", replay_start=date(2024, 9, 1)),
            "weather": WeatherSourceSpec(mode="dates"),
            "harvest_risk": HarvestRiskSpec(crops={"WASHINGTON": "orange", "POMEGRANATE": "pomegranate"}),
            "harvest_policy": HarvestPolicySpec(kind="optimizer", lam=1.0),
            "hal": SCENARIO.hal.model_copy(update={"budget_per_marketing_year_sim": yearly}),
            "valuation": ValuationSpec(),
        }
    )
    with local_chain(8554, settings, seed=False) as lc:
        simulator = Simulator(lc.registry, engine, scenario, log=lambda _: None)
        result = simulator.run()
        outcome = simulator.outcome()
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            money = reports.money_supply(s, lc.registry.deployment.addresses["HalBuyer"].lower())
            stock = reports.stock(s)
            assert all(c.ok for c in money.checks) and all(c.ok for c in stock.checks)
            assert [x.state for x in s.scalars(select(Season))] == ["Finalized"] * 3
            # M6.4: a recommendation per season as of its opening, realized values once it ended.
            recs = list(s.scalars(select(HarvestRecommendation)))
            assert len(recs) == 3 and all(r.realized and r.source == "simulate" for r in recs)
            days = s.scalar(select(func.count()).select_from(HarvestRecommendationDay))
            assert days == (90 - 14 + 1) + 2 * (152 - 61 + 1)
            for r in recs:
                assert set(r.splits) == {"0", "0.25", "0.5", "1", "2"}
                assert r.as_of_day < r.window_start_day
            # §11.3: tree values as of day 0 (per crop) and of each season opening.
            bases = list(s.scalars(select(ValuationBasis)))
            first_open = min(r.as_of_day for r in recs if r.crop_id == 1)
            assert sorted((b.crop_id, b.as_of_day) for b in bases)[:2] == [(1, 0), (1, first_open)]
            assert len(bases) == 2 + 3 and all(b.value_per_kg > 0 for b in bases)
            values = list(s.scalars(select(TreeValuation)))
            per_crop = {b.crop_id: 0 for b in bases}
            for b in bases:
                per_crop[b.crop_id] += 1
            trees = {c.id: c.tree_count for c in scenario.crops}
            assert len(values) == sum(per_crop[c] * trees[c] for c in per_crop)
            assert all(v.flows and int(v.flows[0][3]) > 0 for v in values)
    records = result.summary["records"]
    # Every beneficiary that planned got a split; days respect the per-day capacity.
    assert records["harvest_plans"]
    for _, _, n, days, mean, tail in records["harvest_plans"]:
        assert sum(k for _, k in days) == n and mean >= tail
    # One top-up per marketing year of the calendar: 2026 (+1,000 SIM) and 2027, each on a day of
    # its own year (never next year's money early, while this year's stock is still sold).
    refills = records["hal_refills"]
    assert [r[1] for r in refills] == [2026, 2027]
    assert int(refills[0][2]) == 1_000 * 10**18
    assert all(marketing_year_of_day(scenario, day)[0] == year for day, year, _ in refills)
    assert refills[1][0] == marketing_year_start_day(scenario, 2027)
    assert any(k.startswith("plan:") for k in simulator.data_parts)
    assert outcome["policy"]["kind"] == "optimizer"
    assert outcome["harvested_grams"] == result.summary["totals"]["harvested_grams"]


def test_first_harvest_day_on_the_day_the_harvest_starts(engine: Engine, settings: Settings) -> None:
    """plan_deadline_offset 1: the harvest starts on the window's first day, which has trees to pick."""
    truncate_all(engine)
    crops = [c.model_copy(update={"plan_deadline_offset": 1}) for c in SCENARIO.crops]
    scenario = SCENARIO.model_copy(update={"crops": crops})
    with local_chain(8558, settings, seed=False) as lc:
        result = Simulator(lc.registry, engine, scenario, log=lambda _: None).run()
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            assert [x.state for x in s.scalars(select(Season))] == ["Finalized"] * 3
    harvests = result.summary["records"]["harvests"]
    assert len(harvests) == 16
    days = {day for _, _, day, *_ in harvests}
    starts = {season_schedule(scenario, spec).window_start_day for spec in scenario.seasons}
    assert starts <= days  # every season picked trees on its first window day


def test_a_full_run_that_left_work_undone_fails(
    engine: Engine, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Balanced books do not prove the scenario was played: unharvested seasons fail the run,
    unless the run was stopped on purpose with `until`."""
    truncate_all(engine)
    monkeypatch.setattr(Simulator, "harvest", lambda self, run, run_id: None)
    with local_chain(8559, settings, seed=False) as lc:
        simulator = Simulator(lc.registry, engine, SCENARIO, log=lambda _: None)
        with pytest.raises(SimulationError, match=r"incomplete run: .*not Finalized"):
            simulator.run()
    truncate_all(engine)
    with local_chain(8559, settings, seed=False) as lc:
        simulator = Simulator(lc.registry, engine, SCENARIO, log=lambda _: None)
        with pytest.raises(SimulationError, match="until must be"):
            simulator.run(until=-1)
        # Day 5 has no work: the clock still ends there, and the run says it is partial.
        stopped = simulator.run(until=5)
        assert lc.registry.contract("SimClock").functions.today().call() == 5
        with session_scope(engine) as s:
            row = s.get(SimulationRun, stopped.run_id)
            assert row is not None and row.summary is not None
            assert (row.summary["requested_day"], row.summary["complete"]) == (5, False)
    assert (stopped.final_day, stopped.requested_day, stopped.complete) == (5, 5, False)


def test_preflight_refuses_a_chain_whose_clock_has_moved(engine: Engine, settings: Settings) -> None:
    """Checked before the first transaction: nothing is minted on a chain the run cannot play."""
    truncate_all(engine)
    with local_chain(8560, settings, seed=False) as lc:
        clock = lc.registry.contract("SimClock")
        admin = lc.registry.w3.eth.accounts[0]
        tx = clock.functions.advanceTo(20).transact({"from": admin})
        lc.registry.w3.eth.wait_for_transaction_receipt(tx)
        with pytest.raises(SimulationError, match=r"not empty.*SimClock\.today=20"):
            Simulator(lc.registry, engine, SCENARIO, log=lambda _: None).run()
        assert lc.registry.contract("MockSIM").functions.totalSupply().call() == 0
        with session_scope(engine) as s:
            assert s.scalar(select(func.count()).select_from(SimulationRun)) == 0


def test_hal_buys_what_its_budget_still_pays_for(engine: Engine, settings: Settings) -> None:
    """A sale larger than the Hal's remaining budget is cut to what the budget pays for, so the
    budget is spent down to less than a gram's price instead of leaving a whole sale unsold."""
    truncate_all(engine)
    scenario = SCENARIO.model_copy(update={"hal": SCENARIO.hal.model_copy(update={"budget_sim": 1_500})})
    with local_chain(8561, settings, seed=False) as lc:
        result = Simulator(lc.registry, engine, scenario, log=lambda _: None).run()
        left = lc.registry.contract("HalBuyer").functions.budget().call()
    paid = sum(r[4] for r in result.summary["records"]["hal_sales"])
    assert paid + left == 1_500 * 10**18
    assert left < 10**17  # under 0.1 SIM: about the price of a few grams
    # What waited for the Hal after the money ran out expired, and the report says why.
    assert result.operations["hal"]["unsold_grams"]["budget"] > 0


def test_fifo_sale_order_plays_to_the_end(engine: Engine, settings: Settings) -> None:
    """`hal.sale_order: fifo` changes who reaches the Hal first, not the books."""
    truncate_all(engine)
    scenario = SCENARIO.model_copy(update={"hal": SCENARIO.hal.model_copy(update={"sale_order": "fifo"})})
    with local_chain(8562, settings, seed=False) as lc:
        simulator = Simulator(lc.registry, engine, scenario, log=lambda _: None)
        result = simulator.run()
        outcome = simulator.outcome()
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            money = reports.money_supply(s, lc.registry.deployment.addresses["HalBuyer"].lower())
            assert all(c.ok for c in money.checks)
    assert outcome["sale_order"] == "fifo"
    by_account = outcome["hal_sales_by_account"]
    assert sum(int(v["paid_wei"]) for v in by_account.values()) == int(outcome["hal_paid_wei"])
    assert result.summary["totals"]["hal_grams"] > 0


def test_keyed_draws_decide_by_what_they_are_about(engine: Engine, settings: Settings) -> None:
    """Under `behavior.draws: keyed` every behaviour decision is the draw of its own key, not the next
    number of a shared stream: the run's decisions are exactly the ones the keys predict."""
    truncate_all(engine)
    b = SCENARIO.behavior.model_copy(update={"draws": "keyed"})
    scenario = SCENARIO.model_copy(update={"behavior": b})
    seed = scenario.seed
    with local_chain(8563, settings, seed=False) as lc:
        simulator = Simulator(lc.registry, engine, scenario, log=lambda _: None)
        result = simulator.run()
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            stock = reports.stock(s)
            assert all(c.ok for c in stock.checks), stock.checks
    assert result.complete
    records = result.summary["records"]

    crop_of = {r.season_id: r.spec for r in simulator.seasons}
    rejected = {(sid, tree): bool(flag) for sid, tree, _, _, _, flag in records["harvests"]}
    expected = {
        (sid, tree): keyed_draw(
            seed, DRAW_REPORT_REJECTED, crop_of[sid].crop_id, crop_of[sid].marketing_year, tree
        )
        < b.report_rejected_probability
        for sid, tree in rejected
    }
    assert rejected == expected

    for r in simulator.seasons:
        assert r.forgot == {
            t
            for t in r.trees
            if keyed_draw(seed, DRAW_NO_PLAN, r.spec.crop_id, r.spec.marketing_year, t)
            < b.no_plan_probability
        }
    assert any(r.forgot for r in simulator.seasons)  # the scenario exercises the decision

    index = {a.key: a.index for a in scenario.actors}
    assert simulator.no_claim
    for (account, lot_id), skipped in simulator.no_claim.items():
        crop, grade, location, week, storage, _ = simulator.lots[lot_id]["spec"]
        draw = keyed_draw(seed, DRAW_NO_CLAIM, index[account], crop, grade, location, week, storage)
        assert skipped == (draw < b.no_claim_probability)

    for tree_id, _, _ in records["tree_sales"]:
        assert keyed_draw(seed, DRAW_TREE_BUY, tree_id) < TREE_BUY_PROBABILITY


HYBRID = load_scenario_v2(BACKEND_ROOT / "tests" / "fixtures" / "scenario-small-hybrid.yaml")


def test_hybrid_agreement_pays_fees_and_forfeits_unpaid_shares(engine: Engine, settings: Settings) -> None:
    """M11.4 (ADR-0013, K12): beneficiaries pay the fee right after the snapshot as far as their SIM
    goes; the unpaid trees' shares go to the producer on approval. The chain, the projections and
    the reports agree, and the same seed gives the same summary."""
    truncate_all(engine)
    with local_chain(8565, settings, seed=False) as lc:
        simulator = Simulator(lc.registry, engine, HYBRID, log=lambda _: None)
        result = simulator.run()
        outcome = simulator.outcome()
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            money = reports.money_supply(s, lc.registry.deployment.addresses["HalBuyer"].lower())
            stock = reports.stock(s)
            assert all(c.ok for c in money.checks) and all(c.ok for c in stock.checks)
            forfeited = list(
                s.scalars(select(HarvestReport).where(HarvestReport.forfeited_grams.is_not(None)))
            )
            fees_on_chain = money.service_fees_paid
    records = result.summary["records"]
    payments, forfeits = records["fee_payments"], records["forfeits"]
    paid_trees = sum(r[2] for r in payments)
    assert paid_trees > 0 and sum(r[3] for r in payments) > 0  # both happen with this fee
    assert fees_on_chain == sum(int(r[4]) for r in payments) == int(outcome["fees_paid_total_wei"])
    assert fees_on_chain == paid_trees * HYBRID.default_agreement.fee_wei
    # Every forfeit the run recorded is the one the chain approved, with the contract's rounding.
    assert sorted((r.season_id, r.tree_id, r.forfeited_grams) for r in forfeited) == sorted(
        map(tuple, forfeits)
    )
    assert all(r.beneficiary_grams in (None, 0) for r in forfeited)
    assert outcome["forfeited_trees"] == len(forfeits) > 0
    # M11.5: the per-season split agrees with the records (fees, forfeits) and is all there.
    seasons = outcome["season_results"]
    assert len(seasons) == result.summary["totals"]["seasons"]
    assert sum(int(r["fees_wei"]) for r in seasons) == int(outcome["fees_paid_total_wei"])
    assert sum(r["forfeited_trees"] for r in seasons) == len(forfeits)
    assert all(int(r["producer_value_wei"]) > 0 for r in seasons)
    assert sum(int(r["beneficiary_value_wei"]) for r in seasons) > 0
    assert int(outcome["producer_sim_change_wei"]) != 0

    truncate_all(engine)
    with local_chain(8566, settings, seed=False) as lc:
        second = Simulator(lc.registry, engine, HYBRID, log=lambda _: None).run()
    assert second.summary_hash == result.summary_hash
