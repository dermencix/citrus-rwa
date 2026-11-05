"""End-to-end: a real Anvil node, the Foundry deploy + lifecycle scripts, then the indexer.

This is M2's definition of done: projections match the chain, re-indexing changes nothing, and a
reorg is rolled back cleanly.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, inspect, select
from web3 import Web3

from citrus.chain.registry import Registry
from citrus.config import Settings
from citrus.db.models import PROJECTION_TABLES, Lot, LotBalance, Season, SimBalance, TreeSeason
from citrus.db.session import session_scope
from citrus.domain import reports
from citrus.indexer.service import index_once, rebuild
from citrus.indexer.verify import verify
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain

pytestmark = pytest.mark.integration

PORT = 8546

ADMIN = "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266"
PRODUCER = "0x70997970c51812dc3a010c7d01b50e0d17dc79c8"
TREASURY = "0x90f79bf6eb2c4f870365e785982e1f101e93b906"
AYSE = "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65"
MEHMET = "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc"
BUYER = "0x976ea74026e726554db657fa54763abd0c3a0aa9"
SIM = 10**18


@pytest.fixture(scope="module")
def chain(engine: Engine, settings: Settings) -> Iterator[tuple[Registry, Settings]]:
    with local_chain(PORT, settings) as lc:
        lc.forge_script("script/PlayLifecycle.s.sol")
        truncate_all(engine)
        yield lc.registry, lc.settings


def projection_snapshot(engine: Engine) -> dict[str, list[tuple[Any, ...]]]:
    """Every projection row, sorted, for equality checks."""
    snapshot = {}
    with session_scope(engine) as s:
        for model in PROJECTION_TABLES:
            columns = [c.key for c in inspect(model).columns]
            rows = s.execute(select(*[getattr(model, c) for c in columns])).all()
            snapshot[model.__tablename__] = sorted(tuple(r) for r in rows)
    return snapshot


def test_projections_match_chain_after_lifecycle(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    run = index_once(engine, registry, settings)
    assert run.ingest.inserted > 0
    assert run.projected == run.ingest.inserted

    with session_scope(engine) as s:
        assert verify(s, registry) == []

        # Same numbers as contracts/test/Lifecycle.t.sol
        lot = s.scalars(select(Lot)).one()
        assert (lot.approved_grams, lot.claimed_grams, lot.total_supply) == (73_470, 73_470, 73_470)
        balances = {b.account: b.balance for b in s.scalars(select(LotBalance))}
        assert balances == {AYSE: 21_429, PRODUCER: 22_041, BUYER: 30_000}
        sim = {b.account: int(b.balance) for b in s.scalars(select(SimBalance))}
        assert sim[TREASURY] == 12 * SIM + 75 * SIM // 10
        assert sim[PRODUCER] == 1_188 * SIM
        season = s.scalars(select(Season)).one()
        assert (season.state, season.tree_count, season.approved) == ("Finalized", 1, 1)
        assert s.scalars(select(TreeSeason)).one().beneficiary == AYSE


def test_reindexing_and_rebuild_change_nothing(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    index_once(engine, registry, settings)
    before = projection_snapshot(engine)

    again = index_once(engine, registry, settings)
    assert (again.ingest.inserted, again.projected) == (0, 0)
    assert projection_snapshot(engine) == before

    rebuild(engine, registry)
    assert projection_snapshot(engine) == before


def test_hal_sale_and_waste_keep_reports_consistent(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    hal, sim, harvest = (registry.contract(n) for n in ("HalBuyer", "MockSIM", "CitrusHarvestToken"))
    cs = Web3.to_checksum_address
    hal.functions.configureProduct(1, 1, 25 * 10**15, 100_000, 4_000).transact({"from": cs(ADMIN)})
    sim.functions.mint(hal.address, 5_000 * SIM, "hal budget").transact({"from": cs(ADMIN)})
    harvest.functions.setApprovalForAll(hal.address, True).transact({"from": cs(AYSE)})
    hal.functions.sellToHal(1, 10_000, 0).transact({"from": cs(AYSE)})
    # Waste: the buyer throws away 1 kg (a burn that is not a Hal purchase).
    harvest.functions.burn(cs(BUYER), 1, 1_000).transact({"from": cs(BUYER)})

    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        lot = s.get(Lot, 1)
        assert lot is not None
        assert (lot.consumed_grams, lot.burned_grams - lot.consumed_grams) == (10_000, 1_000)

        stock = reports.stock(s)
        assert all(c.ok for c in stock.checks), stock.checks
        assert (stock.total.consumed, stock.total.wasted, stock.total.circulating) == (10_000, 1_000, 62_470)

        money = reports.money_supply(s, hal.address.lower())
        assert all(c.ok for c in money.checks), money.checks
        assert money.minted_by_reason["hal budget"] == 5_000 * SIM
        assert money.held_by_group["hal"] == 5_000 * SIM - 245 * SIM  # 10 kg at 25 SIM/kg minus slope


def test_reorg_is_rolled_back(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    w3 = registry.w3
    sim = registry.contract("MockSIM")
    index_once(engine, registry, settings)

    snapshot_id = w3.provider.make_request("evm_snapshot", [])["result"]  # type: ignore[arg-type]
    sim.functions.transfer(Web3.to_checksum_address(MEHMET), 100 * SIM).transact(
        {"from": Web3.to_checksum_address(AYSE)}
    )
    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert int(s.get(SimBalance, MEHMET).balance) == 10_100 * SIM  # type: ignore[union-attr]

    # Replace the indexed block with a different one at the same height.
    w3.provider.make_request("evm_revert", [snapshot_id])  # type: ignore[arg-type]
    sim.functions.transfer(Web3.to_checksum_address(BUYER), 5 * SIM).transact(
        {"from": Web3.to_checksum_address(AYSE)}
    )

    run = index_once(engine, registry, settings)
    assert run.ingest.reorged
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        assert int(s.get(SimBalance, MEHMET).balance) == 10_000 * SIM  # type: ignore[union-attr]
        assert int(s.get(SimBalance, BUYER).balance) == 9_255 * SIM  # type: ignore[union-attr]
