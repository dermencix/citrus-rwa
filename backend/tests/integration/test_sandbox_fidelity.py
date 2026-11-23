"""The sandbox is the real exchange (M7.6.2): a seeded sandbox run of trader bots is replayed, action
by action, on the real API and Rust engine with the same accounts; every order gets the same answer
(accepted or the same reject code), the engine makes the same fills, and after settlement every
account holds the same SIM and produce. If the engine's or the API's rules change, this fails until
`citrus/bots/sandbox.py` follows. Skipped without Foundry or cargo."""

import itertools
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from web3 import Web3

from citrus.bots.client import ApiClient, ApiRefused, BotAccount
from citrus.bots.common import Quote
from citrus.bots.sandbox import KG, SIM, BotEntry, LotSpec, PricePath, Sandbox, SandboxConfig
from citrus.bots.traders import make_trader
from citrus.chain.registry import call
from citrus.config import Settings
from citrus.db.session import session_scope
from citrus.exchange.metrics import Tape, quality
from citrus.exchange.metrics.live import live_tape
from citrus.exchange.order import BUY, PRICE_TICK, SELL
from citrus.indexer.service import index_once
from tests.integration.bot_stack import ApiOverTestClient, exchange_stack, sync
from tests.integration.test_exchange import AYSE, Stack, client_for, send

pytestmark = pytest.mark.integration

PORT = 8569
F = 25 * SIM // KG
ROUNDS = 12
DAYS = 2


@pytest.fixture(scope="module")
def stack(engine: Engine, settings: Settings) -> Iterator[Stack]:
    with exchange_stack(engine, settings, PORT) as s:
        yield s


def test_a_sandbox_run_replays_identically_on_the_engine(stack: Stack, engine: Engine) -> None:
    registry, w3 = stack.lc.registry, stack.lc.registry.w3
    accounts = list(w3.eth.accounts)
    admin = accounts[0]
    seller, buyers = Web3.to_checksum_address(AYSE), [accounts[20], accounts[21]]
    names = [a.lower() for a in [seller, *buyers]]

    # Real accounts: approvals and SIM; each with its own API session.
    bots: dict[str, BotAccount] = {}
    for address in [seller, *buyers]:
        api = ApiClient("", http=ApiOverTestClient(client_for(stack, engine)))
        bot = BotAccount(registry, api, address, salt=itertools.count(1).__next__)
        bot.setup(0 if address == seller else 3_000 * SIM, admin, "trader bot", hal=False)
        bots[address.lower()] = bot
    sync(stack, engine)
    reader: TestClient = client_for(stack, engine)
    lot = reader.get("/lots/1").json()
    day = reader.get("/clock").json()["day"]
    harvest, sim = registry.contract("CitrusHarvestToken"), registry.contract("MockSIM")

    def sim_of(a: str) -> int:
        return int(call(w3, sim.functions.balanceOf(Web3.to_checksum_address(a))))

    def grams_of(a: str) -> int:
        return int(call(w3, harvest.functions.balanceOf(Web3.to_checksum_address(a), 1)))

    # The sandbox, mirroring them: the same day, lot, balances and fee.
    config = SandboxConfig(
        days=DAYS,
        lots=(
            LotSpec(1, lot["crop_id"], lot["grade"], day, lot["expiry_day"], {names[0]: grams_of(seller)}),
        ),
        prices={(lot["crop_id"], lot["grade"]): PricePath(F)},
        rounds_per_day=ROUNDS,
        start_day=day,
    )
    limits = {
        "participation_bps": 6_000,
        "cancel_bps": 2_500,
        "max_order_g": 6 * KG,
        "max_orders_per_day": 1_000,
    }
    entries = [
        BotEntry(
            names[0],
            make_trader(
                "trader", preset="noise", limits=limits, params={"role": 2, "sigma_bps": 400}, seed=11
            ),
            0,
        )
    ] + [
        BotEntry(
            n,
            make_trader(
                "trader", preset="noise", limits=limits, params={"role": 1, "sigma_bps": 400}, seed=12 + i
            ),
            0,
        )
        for i, n in enumerate(names[1:])
    ]
    sb = Sandbox(config, entries, seed=3)
    for n in names:
        sb.fund(n, sim_of(n))
    # A few hand-made orders that must be refused or rest: a post-only that crosses, a buy beyond
    # the balance, a sell of more than is held.
    sb.place(names[0], 1, SELL, 2_600 * PRICE_TICK, 2 * KG, day, True)
    sb.place(names[1], 1, BUY, 2_600 * PRICE_TICK, 1 * KG, day, True)
    sb.place(names[1], 1, BUY, 2_000 * PRICE_TICK, 10_000 * KG, day, True)
    sb.place(names[0], 1, SELL, 3_000 * PRICE_TICK, 10_000 * KG, day, True)
    for _ in range(DAYS):
        for _ in range(ROUNDS):
            sb.run_round()
        sb.advance_day()
    assert sum(1 for f in sb.fills if f.status == "settled") >= 4, "the run should trade"
    assert {e.outcome for e in sb.events} >= {"accepted", "post_only_would_cross", "insufficient_sim"}

    # Replay, round by round; the operator settles at each round's end, the clock turns each day.
    real_hash: dict[str, str] = {}
    outcomes: list[str] = []
    events = list(sb.events)
    current = (events[0].day, events[0].round) if events else (day, 0)
    clock = registry.contract("SimClock")
    for e in events:
        while e.day > current[0]:
            sync(stack, engine)
            send(registry, clock.functions.advanceTo(current[0] + 1), admin)
            sync(stack, engine)
            current = (current[0] + 1, e.round)
        if e.round != current[1]:
            sync(stack, engine)
            current = (e.day, e.round)
        bot = bots[e.trader]
        if e.kind == "place":
            d: dict[str, Any] = e.detail
            q = Quote(d["lot"], d["side"], 0, d["price"], d["amount"], d["valid_until"], d["post_only"])
            try:
                real_hash[d.get("hash", "")] = bot.place(q, 0)
                outcomes.append("accepted")
            except ApiRefused as exc:
                outcomes.append(exc.code)
        elif e.kind == "cancel":
            try:
                bot.cancel(real_hash[e.detail["hash"]])
                outcomes.append("ok")
            except ApiRefused:
                outcomes.append("not_open")
        else:
            raise AssertionError(f"unexpected action {e.kind}")
    sync(stack, engine)
    while current[0] < sb.day:
        send(registry, clock.functions.advanceTo(current[0] + 1), admin)
        sync(stack, engine)
        current = (current[0] + 1, 0)
    index_once(engine, registry, stack.lc.settings)

    assert outcomes == [e.outcome for e in events]
    real_fills = [
        (f["buyer"], f["seller"], f["amount"], int(f["price_per_gram"]), f["status"])
        for f in reader.get("/exchange/fills?lot=1&limit=1000").json()
        if f["buyer"] in names and f["seller"] in names
    ]
    sandbox_fills = [(f.buyer, f.seller, f.amount, f.price, f.status) for f in sb.fills]
    assert real_fills == sandbox_fills
    for n in names:
        assert (sim_of(n), grams_of(n)) == (sb.accounts[n].sim, sb.accounts[n].lots.get(1, 0)), n

    # M7.6.3: the live tape (the engine's log replayed) shows the books and trades the sandbox
    # recorded, so the measures agree wherever they do not depend on the clock.
    with session_scope(engine) as s:
        live = live_tape(s)
    sand = sb.tape_now()

    def contents(tape: Tape) -> list[tuple[int, Any, Any]]:
        out: list[tuple[int, Any, Any]] = []
        last: dict[int, Any] = {}
        for b in tape.books:
            if not b.open:
                continue
            key = (
                tuple((o.price, o.remaining, o.trader) for o in b.bids),
                tuple((o.price, o.remaining, o.trader) for o in b.asks),
            )
            if b.lot_id not in last and key == ((), ()):
                continue  # the empty book the live tape opens a lot with
            if last.get(b.lot_id) != key:
                out.append((b.lot_id, *key))
                last[b.lot_id] = key
        return out

    assert contents(live) == contents(sand)
    ql, qs = quality(live), quality(sand)
    for name in (
        "trades",
        "volume_kg",
        "volume_sim",
        "quoted_trades",
        "effective_spread_bps",
        "fill_ratio",
        "maker_share",
        "taker_share",
        "taker_orders",
    ):
        assert getattr(ql, name) == getattr(qs, name), name
    # The sandbox has a reference price and the test chain none: slippage against it is left out.
    for key in ("vs_mid", "vs_best"):
        assert ql.slippage_bps[key] == qs.slippage_bps[key], key
    assert ql.latency["match_to_settled"]["n"] == len(sand.trades)  # every fill has its operator times
    assert all(v >= 0 for v in (ql.latency["match_to_settled"]["p50"], ql.latency["match_to_settled"]["max"]))  # type: ignore[operator]
