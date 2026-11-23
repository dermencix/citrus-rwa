"""M7.6.4 stress on the real stack: Anvil after PlayLifecycle, the Rust engine, the API and the
operator. Heavy order flow as an open load (orders arrive at a fixed rate, nobody waits for an
answer), the operator out for a while and dying mid-batch, the engine restarted under load, and a
price shock through the feed's admin path with the market maker following it.

The hypotheses (steady state, as in chaos engineering): no fill is lost or settled twice, nothing
busts, `verify` and the supply and stock reports stay clean, the engine comes back with the same
books. The tests check those; the timings they print are machine-bound and go to the research note
(docs/research/m7-6-4-stres.md), never into an assertion. The tests share one stack and run in
order (PlayLifecycle leaves ~21 kg with Ayşe and ~22 kg with the producer to trade). Skipped without
Foundry or cargo."""

import itertools
import os
import statistics
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from sqlalchemy import Engine, func, select
from web3 import Web3

from citrus.bots.client import ApiClient, ApiRefused, BotAccount
from citrus.bots.common import Quote
from citrus.bots.fleet import Fleet, parse_config
from citrus.bots.sandbox import KG, SIM
from citrus.chain.registry import call
from citrus.config import Settings
from citrus.db.models import SpotFill, SpotSettlement
from citrus.db.session import session_scope
from citrus.domain.reports import money_supply, stock
from citrus.exchange.checks import buy_cost
from citrus.exchange.engine_client import EngineClient
from citrus.exchange.metrics.live import live_tape
from citrus.exchange.order import BUY, PRICE_TICK, SELL, Order, sign_order
from citrus.indexer.service import index_once
from citrus.indexer.verify import verify
from citrus.oracle.feeder import Feeder, Report
from tests.integration.bot_stack import ApiOverTestClient, exchange_stack, sync
from tests.integration.test_exchange import AYSE, Stack, client_for, send, settler

pytestmark = pytest.mark.integration

PORT = 8575
REF = 25 * SIM // KG
BUYERS = range(20, 30)  # the trader bots' accounts, plain buyers here
RATE = float(os.environ.get("CITRUS_STRESS_RATE", "40"))  # orders a second, open loop (the note: 10, 20, 40)
ORDERS = 120
CROSSING = 12  # of them: 1 kg buys that take Ayşe's 1 kg asks


@pytest.fixture(scope="module")
def stack(engine: Engine, settings: Settings) -> Iterator[Stack]:
    with exchange_stack(engine, settings, PORT) as s:
        yield s


@pytest.fixture(scope="module")
def buyers(stack: Stack, engine: Engine) -> list[Any]:
    """Ayşe and the producer may sell lot 1 on the exchange; ten buyers have SIM and approvals."""
    registry, w3 = stack.lc.registry, stack.lc.registry.w3
    spot, sim = registry.contract("CitrusSpotSettlement"), registry.contract("MockSIM")
    accounts = list(w3.eth.accounts)
    for seller in (AYSE, accounts[1]):
        send(
            registry,
            registry.contract("CitrusHarvestToken").functions.setApprovalForAll(spot.address, True),
            seller,
        )
    out = [accounts[i] for i in BUYERS]
    for b in out:
        send(registry, sim.functions.mint(b, 5_000 * SIM, "trader bot"), accounts[0])
        send(registry, sim.functions.approve(spot.address, 2**256 - 1), b)
    sync(stack, engine)
    return out


def account(stack: Stack, engine: Engine, address: str, first_salt: int) -> BotAccount:
    api = ApiClient("", http=ApiOverTestClient(client_for(stack, engine)))
    return BotAccount(
        stack.lc.registry, api, Web3.to_checksum_address(address), salt=itertools.count(first_salt).__next__
    )


def held(api: Any, address: str, lot_id: int = 1) -> int:
    lots = api.get(f"/accounts/{address.lower()}/portfolio").json()["lots"]
    return next((h["balance"] for h in lots if h["lot_id"] == lot_id), 0)


def settle_all(stack: Stack, engine: Engine, rounds: int = 30) -> None:
    for _ in range(rounds):
        index_once(engine, stack.lc.registry, stack.lc.settings)
        settler(stack, engine).run_once()
        index_once(engine, stack.lc.registry, stack.lc.settings)
        with session_scope(engine) as s:
            waiting = s.scalar(
                select(func.count()).select_from(SpotFill).where(SpotFill.status.in_(("matched", "sending")))
            )
        if not waiting:
            return
    raise AssertionError("fills still waiting for the operator")


def consistent(stack: Stack, engine: Engine) -> dict[str, int]:
    """The steady-state hypothesis: every fill settled exactly once, none busted, books clean."""
    registry = stack.lc.registry
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        hal = registry.deployment.addresses["HalBuyer"].lower()
        assert all(c.ok for c in money_supply(s, hal).checks)
        assert all(c.ok for c in stock(s).checks)
        statuses = dict(s.execute(select(SpotFill.status, func.count()).group_by(SpotFill.status)).all())
        on_chain = s.scalar(select(func.count()).select_from(SpotSettlement)) or 0
        pairs = select(SpotSettlement.maker_hash, SpotSettlement.taker_hash).distinct().subquery()
        distinct = s.scalar(select(func.count()).select_from(pairs)) or 0  # a maker meets a taker once
    assert set(statuses) <= {"settled"}, statuses
    assert on_chain == distinct == statuses.get("settled", 0), "a fill settled twice or got lost"
    return statuses


def test_heavy_open_load_loses_nothing(stack: Stack, engine: Engine, buyers: list[Any]) -> None:
    registry = stack.lc.registry
    spot = registry.contract("CitrusSpotSettlement")
    api = client_for(stack, engine)
    day = api.get("/clock").json()["day"]
    assert held(api, AYSE) >= CROSSING * KG
    ayse = account(stack, engine, AYSE, 1)
    for i in range(CROSSING):
        ayse.place(Quote(1, SELL, 0, REF + i * PRICE_TICK, KG, day + 5, True), 0)

    # Every tenth order takes an ask; the rest are 1 kg bids that rest under them (most order flow
    # does not trade). Signed up front: the load is the API and the engine, not the node's signer.
    signed = []
    for k in range(ORDERS):
        crossing = k % (ORDERS // CROSSING) == 0
        price = REF + 50 * PRICE_TICK if crossing else REF - (10 + k) * PRICE_TICK
        o = Order(
            Web3.to_checksum_address(buyers[k % len(buyers)]),
            BUY,
            1,
            KG,
            price,
            day + 5,
            0,
            10_000 + k,
            not crossing,
        )
        signed.append((o, sign_order(registry.w3, o, spot.address)))
    local = threading.local()

    def client() -> Any:
        if not hasattr(local, "api"):
            local.api = client_for(stack, engine)
        return local.api

    # Open load: order k is due at t0 + k / RATE and goes out then, whatever the others are doing.
    t0 = time.perf_counter() + 0.5

    def submit(k: int) -> tuple[int, float, float]:
        due = t0 + k / RATE
        time.sleep(max(0.0, due - time.perf_counter()))
        o, sig = signed[k]
        r = client().post("/exchange/orders", json={"order": o.message(), "signature": "0x" + sig.hex()})
        done = time.perf_counter()
        return r.status_code, done - due, done

    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(submit, range(ORDERS)))
    codes = [c for c, _, _ in results]
    assert codes == [201] * ORDERS, sorted(set(codes))
    latency = sorted(lat for _, lat, _ in results)
    p50, p95 = statistics.median(latency), latency[int(0.95 * (len(latency) - 1))]
    span = max(d for _, _, d in results) - t0
    print(
        f"\nopen load: {ORDERS} orders at {RATE:g}/s in {span:.2f}s;"
        f" API p50 {p50 * 1000:.0f} ms, p95 {p95 * 1000:.0f} ms, max {latency[-1] * 1000:.0f} ms"
    )
    started = time.perf_counter()
    settle_all(stack, engine)
    print(f"settled {CROSSING} fills in {time.perf_counter() - started:.2f}s")
    assert consistent(stack, engine)["settled"] >= CROSSING


def test_an_operator_outage_holds_commitments_and_recovers_mid_batch(
    stack: Stack, engine: Engine, buyers: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, w3 = stack.lc.registry, stack.lc.registry.w3
    api = client_for(stack, engine)
    sync(stack, engine)
    day = api.get("/clock").json()["day"]
    producer = list(w3.eth.accounts)[1]
    buyer = buyers[-1]
    seller, trader = account(stack, engine, producer, 50_000), account(stack, engine, buyer, 60_000)
    n = 12
    assert held(api, producer) >= n * KG
    # The operator is down: fills match in the engine and wait.
    for _ in range(n):
        seller.place(Quote(1, SELL, 0, REF, KG, day + 5, True), 0)
        trader.place(Quote(1, BUY, 0, REF, KG, day + 5, False), 0)

    # The API counts what the engine matched but the chain has not settled: an order that would fit
    # the buyer's SIM if the waiting fills were forgotten is refused.
    balance = int(call(w3, registry.contract("MockSIM").functions.balanceOf(buyer)))
    orders = api.get("/exchange/orders", params={"trader": buyer.lower(), "state": "open"}).json()
    open_notional = sum(int(o["price_per_gram"]) * int(o["remaining"]) for o in orders if o["side"] == BUY)
    fee = stack.lc.settings.exchange_fee_bps
    pending = n * (KG * REF + KG * REF * fee // 10_000)
    price = REF - PRICE_TICK
    kg = 0
    while buy_cost(open_notional + (kg + 1) * KG * price, fee) <= balance:
        kg += 1
    assert buy_cost(open_notional + kg * KG * price, fee) + pending > balance
    with pytest.raises(ApiRefused, match="insufficient_sim"):
        trader.place(Quote(1, BUY, 0, price, kg * KG, day + 5, True), 0)

    # The operator comes back in batches of 4, sends the first and dies before recording its hash.
    monkeypatch.setattr("citrus.exchange.settler.MAX_FILLS", 4)
    crashing = settler(stack, engine)
    index_once(engine, registry, stack.lc.settings)
    original = crashing._send

    def send_then_die(batch_id: int) -> None:
        original(batch_id)
        raise RuntimeError("operator killed")

    crashing._send = send_then_die  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="operator killed"):
        crashing.run_once()
    settle_all(stack, engine)  # a fresh operator recovers by nonce and settles the rest
    consistent(stack, engine)


def test_the_engine_restarts_under_load_with_the_same_books(
    stack: Stack, engine: Engine, buyers: list[Any]
) -> None:
    api = client_for(stack, engine)
    sync(stack, engine)
    day = api.get("/clock").json()["day"]
    ayse, buyer = account(stack, engine, AYSE, 70_000), account(stack, engine, buyers[-2], 80_000)
    for i in range(6):
        ayse.place(Quote(1, SELL, 0, REF + (60 + i) * PRICE_TICK, KG, day + 5, True), 0)
        buyer.place(Quote(1, BUY, 0, REF - (200 + i) * PRICE_TICK, KG, day + 5, True), 0)
    buyer.place(Quote(1, BUY, 0, REF + 62 * PRICE_TICK, 3 * KG, day + 5, False), 0)  # takes three asks
    engine_api = EngineClient(stack.engine_url)
    before = (engine_api.state(), engine_api.book(1, 200), engine_api.fills())
    stack.stop_engine()
    stack.start_engine()
    assert (engine_api.state(), engine_api.book(1, 200), engine_api.fills()) == before
    settle_all(stack, engine)  # the operator carries on from where it was
    consistent(stack, engine)
    with session_scope(engine) as s:
        tape = live_tape(s)
        fills = s.scalar(select(func.count()).select_from(SpotFill)) or 0
    assert len(tape.trades) == fills


def test_a_price_shock_moves_the_market_maker_and_nothing_breaks(
    stack: Stack, engine: Engine, buyers: list[Any]
) -> None:
    registry, w3 = stack.lc.registry, stack.lc.registry.w3
    accounts = list(w3.eth.accounts)
    admin = accounts[0]
    api = client_for(stack, engine)
    lot = api.get("/lots/1").json()
    crop, grade = lot["crop_id"], lot["grade"]
    hal, sim = registry.contract("HalBuyer"), registry.contract("MockSIM")
    send(registry, hal.functions.configureProduct(crop, grade, REF, 500 * KG, 4_000), admin)
    send(registry, sim.functions.mint(hal.address, 50_000 * SIM, "hal budget"), admin)
    sync(stack, engine)
    day = api.get("/clock").json()["day"]
    feeder = Feeder(registry, engine, accounts[17], admin=admin)
    source = feeder.store_evidence({"kind": "stress", "crop": crop, "grade": grade, "day": day})
    feeder.publish(Report(crop, grade, day, REF, source))
    feeder.sync_hal(crop, grade)
    bots = [
        {"name": "mm", "kind": "market_maker", "account": 19, "capital_sim": 20_000},
        {
            "name": "fundamentalist",
            "kind": "trader",
            "preset": "fundamentalist",
            "account": 22,
            "capital_sim": 3_000,
        },
    ]
    fleet = Fleet(
        registry,
        parse_config({"seed": 7, "bots": bots}),
        api_url="",
        fee_bps=stack.lc.settings.exchange_fee_bps,
        http=lambda: ApiOverTestClient(client_for(stack, engine)),
    )
    fleet.setup(admin)
    sync(stack, engine)
    mm = accounts[19].lower()

    def best_mm_bid() -> int | None:
        orders = api.get("/exchange/orders", params={"trader": mm, "state": "open"}).json()
        bids = [int(o["price_per_gram"]) for o in orders if o["side"] == BUY]
        return max(bids) if bids else None

    reports = []
    for _ in range(3):
        reports += fleet.run_once()
        sync(stack, engine)
    before = best_mm_bid()
    assert before is not None and REF * 9 // 10 < before < REF

    # A 40% fall: over the feed's 30% deviation limit, so only the admin path writes it.
    shocked = REF * 6 // 10
    send(registry, registry.contract("SimClock").functions.advanceTo(day + 1), admin)
    source = feeder.store_evidence({"kind": "stress shock", "crop": crop, "grade": grade, "day": day + 1})
    assert (
        feeder.publish(Report(crop, grade, day + 1, shocked, source), admin_reason="stress test shock")
        == "admin"
    )
    feeder.sync_hal(crop, grade)
    sync(stack, engine)
    for _ in range(3):
        reports += fleet.run_once()
        sync(stack, engine)
    after = best_mm_bid()
    assert after is not None and shocked * 9 // 10 < after < shocked, (after, shocked)
    refused = [(r.bot, c) for r in reports for c in r.rejected if not c.startswith("cancel:")]
    assert refused == [], refused
    settle_all(stack, engine)
    consistent(stack, engine)
