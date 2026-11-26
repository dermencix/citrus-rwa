"""M7.4 end to end on a real chain and a real engine process: a signed order goes through the API,
the engine matches it, `citrus settle` settles it, the indexer projects it and `verify` is clean.
Also: a busted fill, the operator dying mid-batch, an engine restart, and chain cancels and
epochs reaching the engine. Skipped without Foundry or cargo."""

import os
import shutil
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from web3 import Web3

from citrus.api.app import create_app
from citrus.api.deps import get_db, get_deployment, request_session
from citrus.api.routers.exchange import get_engine_client
from citrus.chain.registry import Registry, rpc, send_transaction
from citrus.config import REPO_ROOT, Settings
from citrus.db.models import EngineLog, LotBalance, SimAllowance, SpotFill, SpotOrderState
from citrus.db.session import session_scope
from citrus.devtools.anvil import LocalChain, free_port
from citrus.exchange.engine_client import EngineClient
from citrus.exchange.order import BUY, SELL, Order, order_hash, sign_order
from citrus.exchange.settler import (
    GAS_BASE,
    GAS_PER_FILL,
    SETTLER_ANVIL_INDEX,
    RoundReport,
    SettleError,
    Settler,
)
from citrus.indexer.service import index_once
from citrus.indexer.verify import verify
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain

pytestmark = pytest.mark.integration

PORT = 8566
ENGINE_DIR = REPO_ROOT / "engine"
AYSE = "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65"  # holds lot 1 after PlayLifecycle
MEHMET = "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc"  # 10,000 SIM
SIM = 10**18
P26 = 26 * 10**15  # 26 SIM/kg
P265 = 265 * 10**14


def engine_binary() -> Path:
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo")
    if not Path(cargo).exists() and shutil.which("cargo") is None:
        pytest.skip("cargo not found")
    subprocess.run([cargo, "build", "--quiet"], cwd=ENGINE_DIR, check=True)
    exe = ENGINE_DIR / "target" / "debug" / ("citrus-engine.exe" if os.name == "nt" else "citrus-engine")
    assert exe.exists(), exe
    return exe


@dataclass
class Stack:
    lc: LocalChain
    engine_url: str
    env: dict[str, str]
    binary: Path
    process: subprocess.Popen[bytes] | None = None

    def start_engine(self) -> None:
        self.process = subprocess.Popen([str(self.binary)], cwd=ENGINE_DIR, env=self.env)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if requests.get(self.engine_url + "/health", timeout=1).ok:
                    return
            except requests.RequestException:
                pass
            time.sleep(0.1)
        raise TimeoutError("engine did not start")

    def stop_engine(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            self.process = None


@pytest.fixture(scope="module")
def stack(engine: Engine, settings: Settings) -> Iterator[Stack]:
    binary = engine_binary()
    with local_chain(PORT, settings) as lc:
        lc.forge_script("script/PlayLifecycle.s.sol")
        truncate_all(engine)  # also empties engine_log
        port = free_port()
        env = {
            **os.environ,
            "CITRUS_ENGINE_BIND": f"127.0.0.1:{port}",
            "CITRUS_ENGINE_DATABASE_URL": settings.test_database_url.replace(
                "postgresql+psycopg://", "postgresql://"
            ),
            "CITRUS_DEPLOYMENTS_FILE": str(REPO_ROOT / "contracts" / lc.deployments_file),
            "CITRUS_CHAIN_ID": "31337",
            "RUST_LOG": "warn",
        }
        s = Stack(lc, f"http://127.0.0.1:{port}", env, binary)
        s.start_engine()
        try:
            yield s
        finally:
            s.stop_engine()


def client_for(stack: Stack, engine: Engine) -> TestClient:
    app = create_app()

    def db() -> Iterator[Any]:
        yield from request_session(engine)

    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_deployment] = lambda: stack.lc.registry.deployment
    app.dependency_overrides[get_engine_client] = lambda: EngineClient(stack.engine_url)
    return TestClient(app)


def settler(stack: Stack, engine: Engine) -> Settler:
    registry = stack.lc.registry
    return Settler(
        registry, engine, EngineClient(stack.engine_url), list(registry.w3.eth.accounts)[SETTLER_ANVIL_INDEX]
    )


def send(registry: Registry, fn: Any, sender: str) -> None:
    _, ok = send_transaction(registry.w3, fn, Web3.to_checksum_address(sender))
    assert ok


def new_order(trader: str, side: int, grams: int, price: int, salt: int, *, epoch: int = 0) -> Order:
    return Order(Web3.to_checksum_address(trader), side, 1, grams, price, 10_000, epoch, salt, side == SELL)


def place(api: TestClient, registry: Registry, o: Order) -> dict[str, Any]:
    spot = registry.contract("CitrusSpotSettlement")
    signature = sign_order(registry.w3, o, spot.address)
    r = api.post("/exchange/orders", json={"order": o.message(), "signature": "0x" + signature.hex()})
    assert r.status_code == 201, r.text
    return r.json()


def h(registry: Registry, o: Order) -> str:
    return "0x" + order_hash(o, 31337, registry.contract("CitrusSpotSettlement").address).hex()


def round_and_index(stack: Stack, engine: Engine, op: Settler | None = None) -> RoundReport:
    index_once(engine, stack.lc.registry, stack.lc.settings)
    report = (op or settler(stack, engine)).run_once()
    index_once(engine, stack.lc.registry, stack.lc.settings)
    return report


def test_end_to_end(stack: Stack, engine: Engine) -> None:
    registry, w3 = stack.lc.registry, stack.lc.registry.w3
    spot = registry.contract("CitrusSpotSettlement")
    send(
        registry,
        registry.contract("CitrusHarvestToken").functions.setApprovalForAll(spot.address, True),
        AYSE,
    )
    send(registry, registry.contract("MockSIM").functions.approve(spot.address, 1_000 * SIM), MEHMET)
    api = client_for(stack, engine)

    # The bridge registers the lot and the day before any order can be checked by the engine.
    report = round_and_index(stack, engine)
    assert report.commands >= 2
    assert "1" in EngineClient(stack.engine_url).state()["lots"]

    # ---- happy path: Ayşe's post-only ask rests, Mehmet's bid takes it at 26 SIM/kg.
    ask = new_order(AYSE, SELL, 10_000, P26, 1)
    bid = new_order(MEHMET, BUY, 10_000, P265, 2)
    place(api, registry, ask)
    placed = place(api, registry, bid)
    assert any(e["type"] == "filled" for e in placed["events"])
    report = round_and_index(stack, engine)
    assert (report.new_fills, report.settled, report.busted) == (1, 1, 0)
    total, fee = P26 * 10_000, P26 * 10_000 // 100
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        assert s.get(LotBalance, (1, MEHMET)).balance == 10_000  # type: ignore[union-attr]
        allowance = s.get(SimAllowance, (MEHMET, spot.address.lower()))
        assert allowance is not None and int(allowance.amount) == 1_000 * SIM - total - fee
        fill = s.scalars(select(SpotFill)).one()
        assert (fill.status, fill.maker_hash) == ("settled", h(registry, ask))
        # M7.6.3: the operator's stage times and the engine log's database clock.
        assert fill.seen_at and fill.sent_at and fill.settled_at and fill.settled_block
        assert fill.seen_at <= fill.sent_at <= fill.settled_at
        assert all(row.logged_at is not None for row in s.scalars(select(EngineLog)))
    fills = api.get("/exchange/fills?trader=" + MEHMET).json()
    assert [(f["status"], f["amount"]) for f in fills] == [("settled", 10_000)]
    order = api.get(f"/exchange/orders/{h(registry, bid)}").json()
    assert (order["status"], order["settled"]) == ("filled", 10_000)

    # ---- busted: Mehmet revokes the allowance between the match and the settlement.
    ask2 = new_order(AYSE, SELL, 5_000, P26, 3)
    bid2 = new_order(MEHMET, BUY, 5_000, P26, 4)
    place(api, registry, ask2)
    place(api, registry, bid2)
    send(registry, registry.contract("MockSIM").functions.approve(spot.address, 0), MEHMET)
    report = round_and_index(stack, engine)
    assert (report.settled, report.busted) == (0, 1)
    with session_scope(engine) as s:
        busted = s.scalars(select(SpotFill).where(SpotFill.status == "busted")).one()
        assert (busted.error_name, busted.culprit) == ("SimNotApproved", "taker")
        assert verify(s, registry) == []
    eng = EngineClient(stack.engine_url)
    assert eng.order(h(registry, bid2))["status"] == "stale"  # type: ignore[index]
    restored = eng.order(h(registry, ask2))
    assert restored is not None and (restored["status"], restored["remaining"]) == ("open", "5000")

    # ---- the operator dies after sending a batch, before recording its hash.
    send(registry, registry.contract("MockSIM").functions.approve(spot.address, 1_000 * SIM), MEHMET)
    index_once(engine, registry, stack.lc.settings)
    bid3 = new_order(MEHMET, BUY, 5_000, P26, 5)
    place(api, registry, bid3)
    crashing = settler(stack, engine)

    def send_then_die(batch_id: int) -> None:
        with session_scope(engine) as s:
            from citrus.db.models import SpotSettleBatch

            batch = s.get(SpotSettleBatch, batch_id)
            assert batch is not None
            data = crashing._calldata(batch_id)
            tx = {
                "from": crashing.settler,
                "to": spot.address,
                "data": data,
                "nonce": hex(batch.nonce),
                "gas": hex(GAS_BASE + GAS_PER_FILL),
            }
            rpc(w3, "eth_sendTransaction", [tx])
        raise RuntimeError("operator killed")

    crashing._send = send_then_die  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="killed"):
        crashing.sync_chain(RoundReport())
        crashing.pull_fills(RoundReport())
        crashing.settle_pending(RoundReport())
    report = round_and_index(stack, engine)  # a fresh operator recovers by nonce
    assert (report.settled, report.busted) == (1, 0)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        assert s.get(SpotOrderState, h(registry, ask2)).filled == 5_000  # type: ignore[union-attr]
        assert (
            s.scalars(select(SpotFill).where(SpotFill.status != "settled", SpotFill.status != "busted")).all()
            == []
        )

    # ---- the engine restarts from its log with the same state.
    before = eng.state(), eng.book(1)
    stack.stop_engine()
    stack.start_engine()
    assert (eng.state(), eng.book(1)) == before

    # ---- an on-chain cancel and an epoch bump reach the engine through the bridge.
    ask4 = new_order(AYSE, SELL, 2_000, P265, 6)
    bid4 = new_order(MEHMET, BUY, 2_000, P26 - 10**13, 7)
    place(api, registry, ask4)
    place(api, registry, bid4)
    send(registry, spot.functions.cancel(ask4.as_tuple()), AYSE)
    send(registry, spot.functions.incrementEpoch(), MEHMET)
    round_and_index(stack, engine)
    assert eng.order(h(registry, ask4))["status"] == "cancelled"  # type: ignore[index]
    assert eng.order(h(registry, bid4))["status"] == "expired"  # type: ignore[index]
    with session_scope(engine) as s:
        assert verify(s, registry) == []


def test_a_lost_answer_never_settles_a_fill_twice(
    stack: Stack, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The node's answer to a settle is lost (M7 review P1). The batch was signed and recorded with
    its hash before it went out, so whether the node took it or never saw it, the next round settles
    every fill exactly once: no second transaction, no false `BustFill`. Only a refusal from a node
    that does not know the transaction puts the fills back. Runs after `test_end_to_end` (Mehmet's
    epoch is 1 there)."""
    from citrus.chain.registry import RpcError
    from citrus.db.models import SpotSettleBatch, SpotSettlement
    from citrus.exchange import settler as settler_module

    registry = stack.lc.registry
    api = client_for(stack, engine)
    eng = EngineClient(stack.engine_url)
    real_rpc = settler_module.rpc

    def lose_answer(*, sent: bool, refuse: bool = False) -> None:
        def patched(w3: Web3, method: str, params: list[Any]) -> Any:
            if method != "eth_sendRawTransaction":
                return real_rpc(w3, method, params)
            if sent:
                real_rpc(w3, method, params)
            if refuse:
                raise RpcError(f"{method}: {{'code': -32003, 'message': 'refused'}}")
            raise requests.ConnectionError("the answer was lost")

        monkeypatch.setattr(settler_module, "rpc", patched)

    def match(salt: int) -> tuple[str, str]:
        ask = new_order(AYSE, SELL, 1_000, P26, salt)
        bid = new_order(MEHMET, BUY, 1_000, P26, salt + 1, epoch=1)
        place(api, registry, ask)
        place(api, registry, bid)
        return h(registry, ask), h(registry, bid)

    for salt, sent in ((100, True), (110, False)):
        ask, bid = match(salt)
        lose_answer(sent=sent)
        with pytest.raises(requests.ConnectionError):
            round_and_index(stack, engine)
        with session_scope(engine) as s:
            batch = s.scalars(select(SpotSettleBatch).order_by(SpotSettleBatch.batch_id.desc())).first()
            assert batch is not None and (batch.status, batch.raw_tx is not None) == ("sending", True)
            fill = s.scalars(select(SpotFill).where(SpotFill.maker_hash == ask)).one()
            assert fill.status == "sending"
        monkeypatch.setattr(settler_module, "rpc", real_rpc)
        # The node had it (or now gets the same bytes): one settlement, one done batch, no bust.
        report = round_and_index(stack, engine)
        assert (report.settled, report.busted) == (1, 0), (sent, report)
        assert round_and_index(stack, engine).batches == 0  # nothing is left to send
        with session_scope(engine) as s:
            fill = s.scalars(select(SpotFill).where(SpotFill.maker_hash == ask)).one()
            assert (fill.status, fill.tx_hash) == ("settled", batch.tx_hash)
            assert len(s.scalars(select(SpotSettlement).where(SpotSettlement.maker_hash == ask)).all()) == 1
            assert s.get(SpotSettleBatch, batch.batch_id).status == "done"  # type: ignore[union-attr]
            assert s.get(SpotOrderState, bid).filled == 1_000  # type: ignore[union-attr]
            assert verify(s, registry) == []
        assert eng.order(bid)["status"] == "filled"  # type: ignore[index]

    # A refusal from a node that does not have the transaction: nothing was sent, the fill goes back
    # to `matched` and the next batch settles it.
    ask, bid = match(120)
    lose_answer(sent=False, refuse=True)
    with pytest.raises(SettleError, match="refused by the node"):
        round_and_index(stack, engine)
    monkeypatch.setattr(settler_module, "rpc", real_rpc)
    with session_scope(engine) as s:
        fill = s.scalars(select(SpotFill).where(SpotFill.maker_hash == ask)).one()
        assert (fill.status, fill.batch_id) == ("matched", None)
        last = s.scalars(select(SpotSettleBatch).order_by(SpotSettleBatch.batch_id.desc())).first()
        assert last is not None and last.status == "failed"
    report = round_and_index(stack, engine)
    assert (report.settled, report.busted) == (1, 0)
    with session_scope(engine) as s:
        assert len(s.scalars(select(SpotSettlement).where(SpotSettlement.maker_hash == ask)).all()) == 1
        assert verify(s, registry) == []


def test_a_fee_change_reaches_the_engine_as_a_logged_command(stack: Stack, engine: Engine) -> None:
    """M7 review: the admin changes the taker fee on chain. The indexer projects `FeeSet`, the API
    checks with it, the bridge hands it to the engine as a `SetFee` command, so the fills that follow
    preview the new fee and the chain charges the same. Replaying the log after a restart reproduces
    every old fill's preview at its own day's rate. Runs after the tests above (Mehmet's epoch is 1)."""
    from citrus.db.models import SpotFee, SpotSettlement

    registry = stack.lc.registry
    spot = registry.contract("CitrusSpotSettlement")
    admin = registry.w3.eth.accounts[0]
    api = client_for(stack, engine)
    eng = EngineClient(stack.engine_url)
    assert api.get("/exchange/fee").json() == {"fee_bps": 100, "source": "chain"}  # constructor's FeeSet

    def trade(salt: int) -> str:
        ask = new_order(AYSE, SELL, 1_000, P26, salt)
        place(api, registry, ask)
        place(api, registry, new_order(MEHMET, BUY, 1_000, P26, salt + 1, epoch=1))
        return h(registry, ask)

    send(registry, spot.functions.setFeeBps(250), admin)
    report = round_and_index(stack, engine)  # indexes FeeSet, then the bridge hands it over
    assert report.batches == 0
    assert int(eng.state()["fee_bps"]) == 250
    assert api.get("/exchange/fee").json() == {"fee_bps": 250, "source": "chain"}
    with session_scope(engine) as s:
        assert s.get(SpotFee, 1).fee_bps == 250  # type: ignore[union-attr]
        assert verify(s, registry) == []
    assert round_and_index(stack, engine).batches == 0  # the engine has it: no second SetFee
    fee_log = [r for r in eng_log(engine) if r == "set_fee"]
    assert fee_log == ["set_fee"]

    ask = trade(200)
    assert round_and_index(stack, engine).settled == 1
    expected = 1_000 * P26 * 250 // 10_000
    with session_scope(engine) as s:
        fill = s.scalars(select(SpotFill).where(SpotFill.maker_hash == ask)).one()
        assert int(fill.fee_preview) == expected
        settled = s.scalars(select(SpotSettlement).where(SpotSettlement.maker_hash == ask)).one()
        assert int(settled.fee) == expected  # what the chain charged
        assert verify(s, registry) == []

    # Back to 1% for what follows; a restart replays the log: the old fills keep their previews.
    send(registry, spot.functions.setFeeBps(100), admin)
    round_and_index(stack, engine)
    before = {f["fill_id"]: f["fee_preview"] for f in eng.fills()}
    stack.stop_engine()
    stack.start_engine()
    assert {f["fill_id"]: f["fee_preview"] for f in eng.fills()} == before
    assert int(eng.state()["fee_bps"]) == 100
    assert any(int(p) == expected for p in before.values())


def eng_log(engine: Engine) -> list[str]:
    """The kinds of the commands in the engine's log, in order."""
    with session_scope(engine) as s:
        return [str(r.command["type"]) for r in s.scalars(select(EngineLog).order_by(EngineLog.seq))]
