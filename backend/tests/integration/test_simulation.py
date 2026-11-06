"""M4/M5 definition of done, on a real chain: a scenario simulates end to end, the money and stock
reports stay consistent, projections match the chain, the same seed gives the same result, Hal
prices go through the signed feed, and real (here: synthetic stand-in) market data can be replayed."""

from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Engine, func, select

from citrus.config import BACKEND_ROOT, Settings
from citrus.data.specs import MarketSeriesSpec, PriceSourceSpec, WeatherSourceSpec
from citrus.db.models import (
    CpiMonthly,
    FeedEvidence,
    HalProduct,
    HalPurchase,
    HarvestReport,
    MarketPrice,
    PriceFeedReport,
    PriceObservation,
    Season,
    SimulationRun,
    TreeSeason,
    WeatherDaily,
)
from citrus.db.session import session_scope
from citrus.domain import reports
from citrus.indexer.service import index_once
from citrus.indexer.verify import verify
from citrus.simulation.runner import RunResult, SimulationError, Simulator
from citrus.simulation.scenario import load_scenario_v2
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain

pytestmark = pytest.mark.integration

SCENARIO = load_scenario_v2(BACKEND_ROOT / "tests" / "fixtures" / "scenario-small.yaml")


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
    totals = first_run.summary["totals"]
    assert totals["seasons"] == 3
    assert totals["harvested_grams"] > 0
    assert totals["hal_grams"] > 0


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


def _synthetic_market(engine: Engine) -> None:
    """Weekly PORTAKAL and NAR rows (Sep 2024 - Aug 2026), constant CPI, and two seasons of weather."""
    with session_scope(engine) as s:
        m = date(2024, 1, 1)
        while m <= date(2026, 12, 1):
            s.add(CpiMonthly(month=m, index=Decimal(100), source="test"))
            m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        d, i = date(2024, 9, 2), 0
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
        while d <= date(2022, 3, 31):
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


def test_replay_mode_uses_real_prices_and_weather(engine: Engine, settings: Settings) -> None:
    truncate_all(engine)
    _synthetic_market(engine)
    series = {"WASHINGTON": ("PORTAKAL",), "POMEGRANATE": ("NAR",)}
    crops = [
        c.model_copy(update={"market_series": MarketSeriesSpec(products=series[c.code])})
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
            real_evidence = [e for e in s.scalars(select(FeedEvidence)) if e.payload["kind"] == "halgov"]
            assert real_evidence and all(e.payload["rows"] for e in real_evidence)
    assert result.summary["data_hash"] is not None
    assert result.summary["totals"]["seasons"] == 3
