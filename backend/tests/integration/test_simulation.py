"""M4 definition of done, on a real chain: a scenario simulates end to end, the money and stock
reports stay consistent, projections match the chain, and the same seed gives the same result."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, func, select

from citrus.config import BACKEND_ROOT, Settings
from citrus.db.models import HalPurchase, HarvestReport, Season, SimulationRun, TreeSeason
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
