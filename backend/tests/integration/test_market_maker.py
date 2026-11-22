"""M7.6.1 end to end: the market maker on a real chain, a real engine and the real API. It sets
itself up, quotes a bid ladder around the feed price, buys from a seller, skews its quotes and
offers what it holds, follows a new price, and on the lot's last day sells the rest to the Hal.
Every order goes through the API's checks; `verify` and the supply report stay clean. Skipped
without Foundry or cargo."""

import os
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from web3 import Web3

from citrus.bots.market_maker import ceil_tick, floor_tick
from citrus.bots.params import KG, SIM, MarketMakerParams
from citrus.bots.runner import MM_ANVIL_INDEX, UNLIMITED, ApiClient, MarketMakerRunner
from citrus.chain.registry import call
from citrus.config import Settings
from citrus.db.session import session_scope
from citrus.devtools.anvil import free_port
from citrus.domain.evidence import evidence_hash
from citrus.domain.reports import money_supply, stock
from citrus.exchange.order import SELL, Order, sign_order
from citrus.exchange.settler import RoundReport as SettleReport
from citrus.indexer.service import index_once
from citrus.indexer.verify import verify
from citrus.oracle.feeder import Feeder, Report
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain
from tests.integration.test_exchange import AYSE, Stack, client_for, engine_binary, send, settler

pytestmark = pytest.mark.integration

PORT = 8567
P25 = 25 * SIM // KG  # 25 SIM/kg


class ApiOverTestClient:
    """`requests.Session.request` on top of the API's TestClient (same cookie jar)."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        kwargs.pop("timeout", None)
        return self.client.request(method, url, **kwargs)


@pytest.fixture(scope="module")
def stack(engine: Engine, settings: Settings) -> Iterator[Stack]:
    binary = engine_binary()
    with local_chain(PORT, settings) as lc:
        lc.forge_script("script/PlayLifecycle.s.sol")
        truncate_all(engine)
        port = free_port()
        env = {
            **os.environ,
            "CITRUS_ENGINE_BIND": f"127.0.0.1:{port}",
            "CITRUS_ENGINE_DATABASE_URL": settings.test_database_url.replace(
                "postgresql+psycopg://", "postgresql://"
            ),
            "CITRUS_DEPLOYMENTS_FILE": str(lc.settings.deployments_file),
            "CITRUS_CHAIN_ID": "31337",
            "RUST_LOG": "warn",
        }
        s = Stack(lc, f"http://127.0.0.1:{port}", env, binary)
        s.start_engine()
        try:
            yield s
        finally:
            s.stop_engine()


def sync(stack: Stack, engine: Engine) -> SettleReport:
    """Index, one operator round (bridge + settlement), index again."""
    index_once(engine, stack.lc.registry, stack.lc.settings)
    report = settler(stack, engine).run_once()
    index_once(engine, stack.lc.registry, stack.lc.settings)
    return report


def book(api: TestClient, lot_id: int) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    b = api.get(f"/exchange/books/{lot_id}?depth=50").json()
    return (
        [(int(lv["price_per_gram"]), lv["grams"]) for lv in b["bids"]],
        [(int(lv["price_per_gram"]), lv["grams"]) for lv in b["asks"]],
    )


def test_market_maker_end_to_end(stack: Stack, engine: Engine) -> None:
    registry, w3 = stack.lc.registry, stack.lc.registry.w3
    accounts = list(w3.eth.accounts)
    admin, mm = accounts[0], accounts[MM_ANVIL_INDEX]
    spot = registry.contract("CitrusSpotSettlement")
    hal = registry.contract("HalBuyer")
    sim = registry.contract("MockSIM")
    harvest = registry.contract("CitrusHarvestToken")
    api = client_for(stack, engine)
    # A tight lot cap so one sale moves the skew visibly; everything else default.
    params = MarketMakerParams(inv_cap_lot_g=10 * KG, inv_cap_total_g=10 * KG)
    bot = MarketMakerRunner(
        registry,
        ApiClient("", http=ApiOverTestClient(api)),
        mm,
        params,
        fee_bps=stack.lc.settings.exchange_fee_bps,
    )
    bot.check()

    # ---- setup: approvals and capital, then nothing left to do.
    done = bot.setup(10_000 * SIM, admin)
    assert len(done) == 4
    assert bot.setup(10_000 * SIM, admin) == []
    assert call(w3, sim.functions.allowance(mm, spot.address)) == UNLIMITED
    sync(stack, engine)  # the bridge opens lot 1's book

    lot = api.get("/lots/1").json()
    crop, grade, expiry = lot["crop_id"], lot["grade"], lot["expiry_day"]

    # ---- no anchor yet (no Hal product, no feed price): no quotes.
    first = bot.run_once()
    assert first.placed == 0 and book(api, 1) == ([], [])

    # ---- the feed publishes 25 SIM/kg: a bid ladder only (nothing held yet).
    feeder = Feeder(registry, engine, accounts[17])
    day = feeder.today()
    source = feeder.store_evidence({"kind": "test", "crop": crop, "grade": grade, "day": day})
    assert evidence_hash({"kind": "test", "crop": crop, "grade": grade, "day": day}) == source
    feeder.publish(Report(crop, grade, day, P25, source))
    r = bot.run_once()
    assert (r.placed, r.cancelled, r.rejected) == (1, 0, [])
    bids, asks = book(api, 1)
    # The 10 kg lot cap trims level 0 (20 kg) to 10 kg and leaves nothing for deeper levels.
    assert (bids, asks) == ([(floor_tick(P25 * 9_850 // 10_000), 10 * KG)], [])
    again = bot.run_once()
    assert (again.placed, again.cancelled, again.kept) == (0, 0, r.placed)

    # ---- Ayşe sells 4 kg into the bot's best bid (a taker); the operator settles it.
    send(registry, harvest.functions.setApprovalForAll(spot.address, True), AYSE)
    index_once(engine, registry, stack.lc.settings)
    best_bid = bids[0][0]
    sell = Order(Web3.to_checksum_address(AYSE), SELL, 1, 4 * KG, best_bid, expiry, 0, 77, False)
    signature = sign_order(w3, sell, spot.address)
    placed = api.post("/exchange/orders", json={"order": sell.message(), "signature": "0x" + signature.hex()})
    assert placed.status_code == 201, placed.text
    assert sync(stack, engine).settled == 1
    held = api.get(f"/accounts/{mm.lower()}/portfolio").json()["lots"]
    assert [(h["lot_id"], h["balance"]) for h in held] == [(1, 4 * KG)]

    # ---- 4 of 10 kg held: both sides 0.8% lower; the old bid is now too generous and goes.
    r = bot.run_once()
    assert r.cancelled >= 1 and r.rejected == []
    bids, asks = book(api, 1)
    skew = 4 * KG * 10_000 // (10 * KG) * params.skew_max_bps // 10_000
    assert bids[0][0] == floor_tick(P25 * (10_000 - 150 - skew) // 10_000)
    assert sum(g for _, g in bids) == 6 * KG  # the rest of the lot cap
    assert asks[0] == (ceil_tick(-(-P25 * (10_000 + 150 - skew) // 10_000)), 4 * KG)
    assert max(p for p, _ in bids) < min(p for p, _ in asks)

    # ---- the next day the feed says 27.5 SIM/kg: the quotes follow.
    send(registry, registry.contract("SimClock").functions.advanceTo(day + 1), admin)
    sync(stack, engine)
    source = feeder.store_evidence({"kind": "test", "crop": crop, "grade": grade, "day": day + 1})
    feeder.publish(Report(crop, grade, day + 1, P25 * 11 // 10, source))
    r = bot.run_once()
    assert r.rejected == [] and r.placed >= 2
    bids, asks = book(api, 1)
    assert bids[0][0] == floor_tick(P25 * 11 // 10 * (10_000 - 150 - skew) // 10_000)
    assert all(o["valid_until_day"] == day + 2 for o in api.get(f"/exchange/orders?trader={mm}").json())

    # ---- the lot's last day: the Hal buys this product now; the bot cancels, then sells to it.
    send(registry, hal.functions.configureProduct(crop, grade, P25, 1_000 * KG, 4_000), admin)
    send(registry, sim.functions.mint(hal.address, 50_000 * SIM, "hal budget"), admin)
    send(registry, registry.contract("SimClock").functions.advanceTo(expiry), admin)
    sync(stack, engine)
    rounds = [bot.run_once() for _ in range(2)]
    index_once(engine, registry, stack.lc.settings)
    assert sum(x.hal_sold_g for x in rounds) == 4 * KG
    assert all(x.placed == 0 and x.rejected == [] for x in rounds)
    assert api.get(f"/accounts/{mm.lower()}/portfolio").json()["lots"] == []
    purchases = api.get(f"/hal/purchases?seller={mm.lower()}").json()
    assert [(p["lot_id"], p["grams"]) for p in purchases] == [(1, 4 * KG)]
    assert api.get(f"/exchange/orders?trader={mm}").json() == []

    with session_scope(engine) as s:
        assert verify(s, registry) == []
        assert all(c.ok for c in money_supply(s, hal.address.lower()).checks)
        assert all(c.ok for c in stock(s).checks)

    # ---- cancel-all on chain: a new epoch, nothing left in the book.
    tx = bot.cancel_all_on_chain()
    assert tx.startswith("0x")
    sync(stack, engine)
    assert int(call(w3, spot.functions.epoch(mm))) == 1
