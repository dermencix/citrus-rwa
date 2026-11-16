"""Every value the contracts accept must project (M2 review): signed PostgreSQL integers and short
strings used to stop the projector on a valid event (201-character mint reason, treeId 2**31,
cropId 32768, SimClock day 2**31). Own chain: the clock is moved to the end of uint32."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from web3 import Web3
from web3.types import TxParams

from citrus.api.app import create_app
from citrus.api.deps import get_db, get_deployment
from citrus.chain.registry import Registry
from citrus.config import Settings
from citrus.db.models import Lot, LotBalance, SimClockState, SimSupplyEvent, TreeOwnership
from citrus.db.session import make_sessionmaker, session_scope
from citrus.indexer.service import index_once
from citrus.indexer.verify import verify
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain

pytestmark = pytest.mark.integration

ADMIN = "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266"
AYSE = "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65"
UINT32_MAX = 2**32 - 1
UINT256_MAX = 2**256 - 1


@pytest.fixture(scope="module")
def chain(engine: Engine, settings: Settings) -> Iterator[tuple[Registry, Settings]]:
    with local_chain(8556, settings, seed=False) as lc:
        truncate_all(engine)
        yield lc.registry, lc.settings


def test_extreme_but_valid_values_project_and_verify(
    chain: tuple[Registry, Settings], engine: Engine
) -> None:
    registry, settings = chain
    cs = Web3.to_checksum_address
    admin: TxParams = {"from": cs(ADMIN)}
    ayse = cs(AYSE)
    sim, trees, harvest, clock = (
        registry.contract(n) for n in ("MockSIM", "CitrusTreeNFT", "CitrusHarvestToken", "SimClock")
    )
    index_once(engine, registry, settings)

    reason = "r" * 201
    sim.functions.mint(ayse, UINT256_MAX // 2, reason).transact(admin)
    trees.functions.mint(ayse, 2**31, 32_768).transact(admin)
    trees.functions.mint(ayse, UINT256_MAX, 65_535).transact(admin)
    for role in (harvest.functions.MINTER_ROLE().call(), harvest.functions.LOT_MANAGER_ROLE().call()):
        harvest.functions.grantRole(role, cs(ADMIN)).transact(admin)
    # crop, grade, location, harvest week, storage, expiry: every field at its maximum
    spec = (65_535, 255, UINT32_MAX, UINT32_MAX, 255, UINT32_MAX)
    harvest.functions.getOrCreateLot(spec).transact(admin)
    harvest.functions.mint(ayse, 1, 2**200).transact(admin)
    clock.functions.advanceTo(2**31).transact(admin)
    clock.functions.advanceTo(UINT32_MAX).transact(admin)

    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        assert s.get(SimClockState, 1).today == UINT32_MAX  # type: ignore[union-attr]
        assert {(t.tree_id, t.crop_id) for t in s.scalars(select(TreeOwnership))} == {
            (2**31, 32_768),
            (UINT256_MAX, 65_535),
        }
        assert s.scalars(select(SimSupplyEvent.reason)).all() == [reason]
        lot = s.get(Lot, 1)
        assert lot is not None
        assert (lot.crop_id, lot.expiry_day, lot.total_supply) == (65_535, UINT32_MAX, 2**200)
        assert s.get(LotBalance, {"lot_id": 1, "account": AYSE}).balance == 2**200  # type: ignore[union-attr]

    # The API returns them as exact integers (JSON has no size limit; browsers lose precision past 2**53).
    app = create_app()
    session_factory = make_sessionmaker(engine)

    def db() -> Iterator[object]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_deployment] = lambda: registry.deployment
    client = TestClient(app)
    tree = client.get(f"/trees/{UINT256_MAX}")
    assert tree.status_code == 200 and tree.json()["tree_id"] == UINT256_MAX
    assert client.get("/lots/1").json()["total_supply"] == 2**200
