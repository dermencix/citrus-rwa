"""M7.6.4: `citrus simulate` with the spot exchange, on a real chain and the real engine.

The small scenario plus an `exchange:` section: bots and beneficiaries trade, the operator settles,
the books stay consistent, the same seed gives the same summary hash, and the scenario without the
section keeps its pinned hashes (`test_simulation.py`). Skipped without Foundry or cargo."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import Engine, func, select

from citrus.config import BACKEND_ROOT, Settings
from citrus.db.models import Actor, SimSupplyEvent, SpotFill
from citrus.db.session import session_scope
from citrus.devtools.anvil import free_port
from citrus.domain import reports
from citrus.exchange.metrics.live import MARKET_MAKER_KEY
from citrus.indexer.service import index_once
from citrus.indexer.verify import verify
from citrus.simulation.runner import RunResult, SimulationError, Simulator
from citrus.simulation.scenario import ScenarioV2, load_scenario_v2, scenario_hash
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain
from tests.integration.test_exchange import Stack, engine_binary

pytestmark = pytest.mark.integration

SMALL = load_scenario_v2(BACKEND_ROOT / "tests" / "fixtures" / "scenario-small.yaml")
EXCHANGE = {
    "rounds_per_day": 1,
    "marketing_years": [2026],
    "bots": [
        {"name": "mm", "kind": "market_maker", "account": 19, "capital_sim": 50_000},
        {"name": "noise", "kind": "trader", "preset": "noise", "account": 20, "capital_sim": 5_000},
        {"name": "consumer", "kind": "consumer", "account": 25, "capital_sim": 10_000},
    ],
    "holders": {"exchange_share": 0.5, "markup_bps": 200, "offer_days": 3},
}
SCENARIO = ScenarioV2.model_validate({**SMALL.model_dump(), "exchange": EXCHANGE})
UNTIL = 75  # the pomegranate season's first weeks: enough to trade, a few minutes for two runs


@contextmanager
def chain_and_engine(engine: Engine, settings: Settings, port: int) -> Iterator[tuple[Any, Settings]]:
    binary = engine_binary()
    truncate_all(engine)  # also empties engine_log and the operator's tables
    with local_chain(port, settings, seed=False) as lc:
        engine_port = free_port()
        env = {
            **os.environ,
            "CITRUS_ENGINE_BIND": f"127.0.0.1:{engine_port}",
            "CITRUS_ENGINE_DATABASE_URL": settings.test_database_url.replace(
                "postgresql+psycopg://", "postgresql://"
            ),
            "CITRUS_DEPLOYMENTS_FILE": str(lc.settings.deployments_file),
            "CITRUS_CHAIN_ID": "31337",
            "RUST_LOG": "warn",
        }
        stack = Stack(lc, f"http://127.0.0.1:{engine_port}", env, binary)
        stack.start_engine()
        try:
            yield lc, lc.settings.model_copy(update={"engine_url": stack.engine_url})
        finally:
            stack.stop_engine()


def simulate(engine: Engine, settings: Settings, port: int) -> RunResult:
    with chain_and_engine(engine, settings, port) as (lc, run_settings):
        result = Simulator(lc.registry, engine, SCENARIO, log=lambda _: None, settings=run_settings).run(
            until=UNTIL
        )
        index_once(engine, lc.registry, lc.settings)
        with session_scope(engine) as s:
            assert verify(s, lc.registry) == []
            money = reports.money_supply(s, lc.registry.deployment.addresses["HalBuyer"].lower())
            stock = reports.stock(s)
            assert all(c.ok for c in money.checks), money.checks
            assert all(c.ok for c in stock.checks), stock.checks
            statuses = dict(s.execute(select(SpotFill.status, func.count()).group_by(SpotFill.status)).all())
            reasons = set(s.scalars(select(SimSupplyEvent.reason)))
            # The live measures find the market maker among the actors (its presence and obligation).
            mm = s.scalar(select(Actor.anvil_index).where(Actor.key == MARKET_MAKER_KEY))
            assert mm == 19, mm
            # M8.6: the terminal labels the bots by their kind.
            kinds = dict(
                s.execute(select(Actor.anvil_index, Actor.kind).where(Actor.anvil_index >= 19)).all()
            )
            assert kinds[19] == "market_maker" and set(kinds.values()) == {"market_maker", "bot"}, kinds
        assert statuses.get("settled", 0) > 0 and set(statuses) <= {"settled"}, statuses
        assert {"market maker", "trader bot"} <= reasons, reasons
        return result


@pytest.fixture(scope="module")
def runs(engine: Engine, settings: Settings) -> list[RunResult]:
    return [simulate(engine, settings, 8552), simulate(engine, settings, 8553)]


def test_the_exchange_trades_and_settles_in_a_simulation(runs: list[RunResult]) -> None:
    first = runs[0]
    records = first.summary["records"]
    fills = records["exchange_fills"]
    assert fills and all(f[7] == "settled" for f in fills)
    sellers = {f[3] for f in fills}
    assert sellers - {"bot:mm", "bot:noise"}, "beneficiaries sold on the exchange"
    assert records["exchange_offers"], "beneficiaries offered part of their Hal share"
    # Lapsed offers had their last call to the bids at the Hal's price (the market maker's bid).
    calls = records["exchange_last_calls"]
    assert calls, "a lapsed offer's rest was offered to the bids before the Hal"
    offered: dict[tuple[str, int], int] = {}
    for _, account, lot_id, grams, _ in records["exchange_offers"]:
        offered[(account, lot_id)] = offered.get((account, lot_id), 0) + grams
    for _, account, lot_id, grams, _ in calls:
        assert grams <= offered[(account, lot_id)]
    assert first.summary["totals"]["exchange_grams"] == sum(f[5] for f in fills)
    assert first.exchange is not None and first.exchange["unit"] == "round"
    assert first.exchange["products"] and first.exchange["rounds"] > 0


def test_the_same_seed_gives_the_same_summary(runs: list[RunResult]) -> None:
    assert runs[0].summary_hash == runs[1].summary_hash


def test_without_the_section_the_scenario_hash_is_unchanged() -> None:
    assert scenario_hash(SMALL) != scenario_hash(SCENARIO)
    assert scenario_hash(ScenarioV2.model_validate(SMALL.model_dump())) == scenario_hash(SMALL)


def test_the_exchange_needs_an_empty_engine(engine: Engine, settings: Settings) -> None:
    with chain_and_engine(engine, settings, 8554) as (lc, run_settings):
        broken = run_settings.model_copy(update={"engine_url": f"http://127.0.0.1:{free_port()}"})
        with pytest.raises(SimulationError, match="needs the engine"):
            Simulator(lc.registry, engine, SCENARIO, log=lambda _: None, settings=broken).run()
