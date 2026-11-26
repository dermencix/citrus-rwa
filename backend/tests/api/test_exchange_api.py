"""Spot exchange API (M7.4): order intake checks against the indexed chain state, forwarding to the
engine, cancels and reads. The engine is a fake here; tests/integration/test_exchange.py runs the
real one."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.api.routers.exchange import get_engine_client
from citrus.db.models import (
    Actor,
    Lot,
    LotBalance,
    OperatorApproval,
    SimAllowance,
    SimBalance,
    SimClockState,
    SpotFee,
    SpotFill,
    SpotOrderState,
    SpotSettlement,
)
from citrus.exchange.engine_client import EngineError, EngineUnavailable
from citrus.exchange.order import BUY, SELL, Order, order_hash, typed_data
from tests.api.test_auth import sign_in
from tests.conftest import FAKE_DEPLOYMENT

SELLER = Account.from_key("0x" + "61" * 32)
BUYER = Account.from_key("0x" + "62" * 32)
SETTLEMENT = FAKE_DEPLOYMENT.addresses["CitrusSpotSettlement"].lower()
PRICE = 25 * 10**15  # 25 SIM/kg
SIM = 10**18


class FakeEngine:
    def __init__(self) -> None:
        self.open: dict[str, list[dict[str, Any]]] = {}
        self.placed: list[dict[str, Any]] = []
        self.orders_by_hash: dict[str, dict[str, Any]] = {}
        self.cancelled: list[str] = []
        self.fail: EngineError | None = None
        self.unpulled: list[dict[str, Any]] = []  # fills the operator has not pulled yet

    def fills(self, after: int | None = None, limit: int = 1_000) -> list[dict[str, Any]]:
        return [f for f in self.unpulled if after is None or int(f["fill_id"]) > after][:limit]

    def orders(self, trader: str, *, open_only: bool = True) -> list[dict[str, Any]]:
        if self.fail:
            raise self.fail
        return self.open.get(trader, [])

    def place_order(self, order: Order, signature: bytes) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        self.placed.append(order.message())
        return {"seq": 7, "events": [{"type": "accepted"}]}

    def order(self, h: str) -> dict[str, Any] | None:
        return self.orders_by_hash.get(h)

    def cancel(self, h: str) -> dict[str, Any]:
        self.cancelled.append(h)
        self.orders_by_hash[h]["status"] = "cancelled"
        return {"seq": 8, "events": []}

    def book(self, lot_id: int, depth: int = 20) -> dict[str, Any] | None:
        if lot_id != 1:
            return None
        level = {"price_per_gram": str(PRICE), "grams": "2000", "orders": 1}
        return {
            "lot_id": "1",
            "open": True,
            "expiry_day": 60,
            "day": 5,
            "last_seq": 9,
            "bids": [],
            "asks": [level],
        }


@pytest.fixture
def engine_fake(client: TestClient) -> Iterator[FakeEngine]:
    fake = FakeEngine()
    client.app.dependency_overrides[get_engine_client] = lambda: fake  # type: ignore[attr-defined]
    yield fake


@pytest.fixture
def market(db: Session) -> None:
    """Day 5; lot 1 (until day 60) with 10 kg for the seller, who approved the exchange; the buyer
    holds 1,000 SIM and approved 1,000 SIM."""
    db.add(SimClockState(id=1, today=5))
    db.add(
        Lot(
            lot_id=1,
            lot_key="0x" + "01" * 32,
            crop_id=1,
            grade=1,
            location_id=7,
            harvest_week=14,
            storage_class=1,
            expiry_day=60,
            total_supply=10_000,
        )
    )
    seller, buyer = SELLER.address.lower(), BUYER.address.lower()
    db.add(LotBalance(lot_id=1, account=seller, balance=10_000))
    db.add(OperatorApproval(token="harvest", owner=seller, operator=SETTLEMENT, approved=True))
    db.add(SimBalance(account=buyer, balance=Decimal(1_000 * SIM)))
    db.add(SimAllowance(owner=buyer, spender=SETTLEMENT, amount=Decimal(1_000 * SIM)))
    db.commit()


def _order(account: Any, side: int, grams: int, price: int = PRICE, **kw: Any) -> Order:
    fields: dict[str, Any] = {
        "trader": account.address,
        "side": side,
        "lot_id": 1,
        "amount": grams,
        "price_per_gram": price,
        "valid_until_day": 100,
        "epoch": 0,
        "salt": 1,
        "post_only": False,
    }
    fields.update(kw)
    return Order(**fields)


def _body(order: Order, account: Any) -> dict[str, Any]:
    message = encode_typed_data(full_message=typed_data(order, 31337, SETTLEMENT))
    signature = Account.sign_message(message, account.key).signature.hex()
    return {"order": order.message(), "signature": "0x" + signature.removeprefix("0x")}


def _code(response: Any) -> str:
    return response.json()["detail"]["code"]


@pytest.mark.usefixtures("market")
def test_a_valid_order_goes_to_the_engine(client: TestClient, engine_fake: FakeEngine) -> None:
    o = _order(SELLER, SELL, 4_000)
    r = client.post("/exchange/orders", json=_body(o, SELLER))
    assert r.status_code == 201, r.text
    assert r.json()["order_hash"] == "0x" + order_hash(o, 31337, SETTLEMENT).hex()
    assert r.json()["seq"] == 7
    assert engine_fake.placed[0]["amount"] == "4000"


@pytest.mark.usefixtures("market")
@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"price_per_gram": PRICE + 1}, "invalid_price_tick"),
        ({"amount": 999}, "order_too_small"),
        ({"lot_id": 2}, "unknown_lot"),
        ({"valid_until_day": 4}, "order_expired"),
        ({"epoch": 1}, "stale_epoch"),
    ],
)
def test_shape_lot_and_epoch_rejections(
    client: TestClient, engine_fake: FakeEngine, change: dict[str, Any], code: str
) -> None:
    r = client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 1_000, **change), SELLER))
    assert (r.status_code, _code(r)) == (422, code)
    assert engine_fake.placed == []


@pytest.mark.usefixtures("market")
def test_a_signature_of_someone_else_is_rejected(client: TestClient, engine_fake: FakeEngine) -> None:
    body = _body(_order(SELLER, SELL, 1_000), BUYER)
    r = client.post("/exchange/orders", json=body)
    assert _code(r) == "invalid_signature"


@pytest.mark.usefixtures("market")
def test_lot_must_be_active_and_order_not_cancelled_on_chain(
    client: TestClient, engine_fake: FakeEngine, db: Session
) -> None:
    o = _order(SELLER, SELL, 1_000)
    db.add(
        SpotOrderState(order_hash="0x" + order_hash(o, 31337, SETTLEMENT).hex(), trader="x", cancelled=True)
    )
    db.commit()
    assert _code(client.post("/exchange/orders", json=_body(o, SELLER))) == "cancelled_on_chain"
    clock = db.get(SimClockState, 1)
    assert clock is not None
    clock.today = 61
    db.commit()
    other = _order(SELLER, SELL, 1_000, salt=2, valid_until_day=200)
    assert _code(client.post("/exchange/orders", json=_body(other, SELLER))) == "lot_not_active"


@pytest.mark.usefixtures("market")
def test_sells_count_open_orders_and_unsettled_fills(
    client: TestClient, engine_fake: FakeEngine, db: Session
) -> None:
    seller = SELLER.address.lower()
    engine_fake.open[seller] = [
        {"remaining": "4000", "order": {"side": SELL, "lotId": "1", "pricePerGram": str(PRICE)}}
    ]
    db.add(
        SpotFill(
            fill_id=1,
            lot_id=1,
            maker_hash="0x01",
            taker_hash="0x02",
            maker_side=SELL,
            buyer="0xb",
            seller=seller,
            amount=3_000,
            price_per_gram=Decimal(PRICE),
            fee_preview=Decimal(0),
            status="sending",
        )
    )
    db.commit()
    # 10 kg held: 4 kg open + 3 kg settling + 3 kg fits, 3.001 kg does not.
    assert client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 3_000), SELLER)).status_code == 201
    r = client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 3_001, salt=2), SELLER))
    assert _code(r) == "insufficient_lot_balance"


@pytest.mark.usefixtures("market")
def test_a_settled_fill_counts_until_its_block_is_projected(
    client: TestClient, engine_fake: FakeEngine, db: Session
) -> None:
    """M7 review P2: the operator marks a fill settled before the indexer moves the balances. Until
    its `Settled` event is projected the fill still counts, or the same grams or SIM would back two
    orders; once projected, the balance has moved and the fill no longer counts."""
    seller, buyer = SELLER.address.lower(), BUYER.address.lower()
    tx = "0x" + "77" * 32
    db.add(
        SpotFill(
            fill_id=1,
            lot_id=1,
            maker_hash="0x01",
            taker_hash="0x02",
            maker_side=SELL,
            buyer=buyer,
            seller=seller,
            amount=6_000,
            price_per_gram=Decimal(PRICE),
            fee_preview=Decimal(PRICE * 60),
            status="settled",
            tx_hash=tx,
        )
    )
    db.commit()
    # The projected balances still hold the 6 kg and the 150 + 1.5 SIM.
    assert _code(client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 4_001), SELLER))) == (
        "insufficient_lot_balance"
    )
    # The buyer owes 150 + 1.5 SIM: 1,000 SIM leave 848.5, i.e. 33.6 kg at 25.25 SIM/kg, not 34.
    r = client.post("/exchange/orders", json=_body(_order(BUYER, BUY, 34_000, salt=2), BUYER))
    assert _code(r) == "insufficient_sim"
    fills = client.get(f"/exchange/fills?trader={seller}").json()
    assert [(f["status"], f["committed"]) for f in fills] == [("settled", True)]

    # The indexer projects the block: the balances move and the fill stops counting.
    db.add(
        SpotSettlement(
            block_number=9,
            log_index=0,
            tx_hash=tx,
            maker_hash="0x01",
            taker_hash="0x02",
            lot_id=1,
            buyer=buyer,
            seller=seller,
            maker_side=SELL,
            amount=6_000,
            price_per_gram=Decimal(PRICE),
            fee=Decimal(PRICE * 60),
        )
    )
    db.get(LotBalance, (1, seller)).balance = 4_000  # type: ignore[union-attr]
    db.get(SimBalance, buyer).balance = Decimal(1_000 * SIM - PRICE * 6_060)  # type: ignore[union-attr]
    db.get(SimAllowance, (buyer, SETTLEMENT)).amount = Decimal(1_000 * SIM - PRICE * 6_060)  # type: ignore[union-attr]
    db.commit()
    assert (
        client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 4_000, salt=3), SELLER)).status_code
        == 201
    )
    assert (
        client.post("/exchange/orders", json=_body(_order(BUYER, BUY, 33_000, salt=4), BUYER)).status_code
        == 201
    )
    fills = client.get(f"/exchange/fills?trader={seller}").json()
    assert [(f["status"], f["committed"]) for f in fills] == [("settled", False)]


@pytest.mark.usefixtures("market")
def test_fills_the_operator_has_not_pulled_count_too(
    client: TestClient, engine_fake: FakeEngine, db: Session
) -> None:
    """M7.6.4: while the operator is down, fills exist only in the engine; they are commitments."""
    seller, buyer = SELLER.address.lower(), BUYER.address.lower()

    def fill(fill_id: int, grams: int, *, busted: bool = False) -> dict[str, Any]:
        return {
            "fill_id": str(fill_id),
            "lot_id": "1",
            "maker_side": SELL,
            "buyer": buyer,
            "seller": seller,
            "amount": str(grams),
            "price_per_gram": str(PRICE),
            "fee_preview": str(grams * PRICE // 100),
            "busted": busted,
        }

    db.add(
        SpotFill(
            fill_id=1,
            lot_id=1,
            maker_hash="0x01",
            taker_hash="0x02",
            maker_side=SELL,
            buyer=buyer,
            seller=seller,
            amount=1_000,
            price_per_gram=Decimal(PRICE),
            fee_preview=Decimal(1_000 * PRICE // 100),
            status="settled",
            tx_hash="0x" + "11" * 32,
        )
    )
    # ... and projected: the balances below already include it (M7 review P2).
    db.add(
        SpotSettlement(
            block_number=3,
            log_index=0,
            tx_hash="0x" + "11" * 32,
            maker_hash="0x01",
            taker_hash="0x02",
            lot_id=1,
            buyer=buyer,
            seller=seller,
            maker_side=SELL,
            amount=1_000,
            price_per_gram=Decimal(PRICE),
            fee=Decimal(1_000 * PRICE // 100),
        )
    )
    db.commit()
    # Fill 1 was pulled (and settled): not counted again. Fills 2 and 3 wait in the engine; 4 busted.
    engine_fake.unpulled = [fill(1, 1_000), fill(2, 3_000), fill(3, 2_000), fill(4, 9_000, busted=True)]
    # The seller holds 10 kg: 5 kg are promised to fills 2 and 3, 5 kg are free.
    assert client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 5_000), SELLER)).status_code == 201
    r = client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 5_001, salt=2), SELLER))
    assert _code(r) == "insufficient_lot_balance"
    # The buyer owes 5 kg x 25 x 1.01 = 126.25 SIM: 1,000 SIM now buy 34.6 kg, not 39.6.
    assert (
        client.post("/exchange/orders", json=_body(_order(BUYER, BUY, 34_600, salt=3), BUYER)).status_code
        == 201
    )
    r = client.post("/exchange/orders", json=_body(_order(BUYER, BUY, 34_604, salt=4), BUYER))
    assert _code(r) == "insufficient_sim"


@pytest.mark.usefixtures("market")
def test_sell_needs_the_exchange_approved(client: TestClient, engine_fake: FakeEngine, db: Session) -> None:
    approval = db.get(OperatorApproval, ("harvest", SELLER.address.lower(), SETTLEMENT))
    assert approval is not None
    approval.approved = False
    db.commit()
    assert (
        _code(client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 1_000), SELLER)))
        == "lot_not_approved"
    )


@pytest.mark.usefixtures("market")
def test_buys_reserve_the_taker_fee(client: TestClient, engine_fake: FakeEngine, db: Session) -> None:
    # 1,000 SIM buys 1,000 / (25 x 1.01) = 39.6 kg at most.
    grams_ok = 39_600
    assert client.post("/exchange/orders", json=_body(_order(BUYER, BUY, grams_ok), BUYER)).status_code == 201
    r = client.post("/exchange/orders", json=_body(_order(BUYER, BUY, 39_604, salt=2), BUYER))
    assert _code(r) == "insufficient_sim"
    allowance = db.get(SimAllowance, (BUYER.address.lower(), SETTLEMENT))
    assert allowance is not None
    allowance.amount = Decimal(10 * SIM)
    db.commit()
    assert (
        _code(client.post("/exchange/orders", json=_body(_order(BUYER, BUY, 1_000, salt=3), BUYER)))
        == "sim_not_approved"
    )


@pytest.mark.usefixtures("market")
def test_the_fee_in_force_is_the_projected_one(
    client: TestClient, engine_fake: FakeEngine, db: Session
) -> None:
    """M7 review: the API checks buys with the rate the chain charges (`FeeSet`), not its setting."""
    assert client.get("/exchange/fee").json() == {"fee_bps": 100, "source": "config"}
    db.add(SpotFee(id=1, fee_bps=200))
    db.commit()
    assert client.get("/exchange/fee").json() == {"fee_bps": 200, "source": "chain"}
    # 1,000 SIM buys 1,000 / (25 x 1.02) = 39.215 kg at most: 39.6 kg fitted at 1%, no longer.
    r = client.post("/exchange/orders", json=_body(_order(BUYER, BUY, 39_600), BUYER))
    assert _code(r) == "insufficient_sim"
    assert (
        client.post("/exchange/orders", json=_body(_order(BUYER, BUY, 39_215, salt=2), BUYER)).status_code
        == 201
    )


@pytest.mark.usefixtures("market")
def test_engine_refusals_and_outage(client: TestClient, engine_fake: FakeEngine) -> None:
    engine_fake.fail = EngineError(422, "post_only_would_cross", "a post-only order would trade at once")
    r = client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 1_000), SELLER))
    assert (r.status_code, _code(r)) == (422, "post_only_would_cross")
    engine_fake.fail = EngineUnavailable("connection refused")
    r = client.post("/exchange/orders", json=_body(_order(SELLER, SELL, 1_000), SELLER))
    assert (r.status_code, _code(r)) == (503, "engine_unavailable")


def _engine_order(h: str, trader: str) -> dict[str, Any]:
    return {
        "order_hash": h,
        "status": "open",
        "seq": 3,
        "filled": "0",
        "remaining": "1000",
        "order": {
            "trader": trader,
            "side": 1,
            "lotId": "1",
            "amount": "1000",
            "pricePerGram": str(PRICE),
            "validUntilDay": 100,
            "epoch": "0",
            "salt": "1",
            "postOnly": False,
        },
        "signature": "0x",
    }


@pytest.mark.usefixtures("market")
def test_only_the_trader_cancels(client: TestClient, engine_fake: FakeEngine, db: Session) -> None:
    h = "0x" + "ab" * 32
    engine_fake.orders_by_hash[h] = _engine_order(h, SELLER.address.lower())
    assert client.post(f"/exchange/orders/{h}/cancel").status_code == 401
    sign_in(client, BUYER)
    assert client.post(f"/exchange/orders/{h}/cancel").status_code == 403
    sign_in(client, SELLER)
    r = client.post(f"/exchange/orders/{h}/cancel")
    assert r.status_code == 200
    assert r.json()["status"] == "cancelled"
    assert engine_fake.cancelled == [h]
    assert client.post(f"/exchange/orders/{'0x' + 'cd' * 32}/cancel").status_code == 404


@pytest.mark.usefixtures("market")
def test_reads_merge_the_chain_state(client: TestClient, engine_fake: FakeEngine, db: Session) -> None:
    h = "0x" + "ab" * 32
    seller = SELLER.address.lower()
    engine_fake.open[seller] = [_engine_order(h, seller)]
    engine_fake.orders_by_hash[h] = _engine_order(h, seller)
    db.add(SpotOrderState(order_hash=h, trader=seller, filled=400, cancelled=False))
    db.add(
        SpotFill(
            fill_id=5,
            lot_id=1,
            maker_hash=h,
            taker_hash="0x02",
            maker_side=SELL,
            buyer="0xb",
            seller=seller,
            amount=400,
            price_per_gram=Decimal(PRICE),
            fee_preview=Decimal(PRICE * 4),
            status="settled",
            tx_hash="0x" + "11" * 32,
        )
    )
    db.commit()
    listed = client.get(f"/exchange/orders?trader={SELLER.address}").json()
    assert (listed[0]["order_hash"], listed[0]["settled"], listed[0]["price_per_gram"]) == (
        h,
        400,
        str(PRICE),
    )
    assert client.get(f"/exchange/orders/{h}").json()["remaining"] == 1000
    assert client.get(f"/exchange/orders/{'0x' + 'cd' * 32}").status_code == 404
    book = client.get("/exchange/books/1").json()
    assert book["asks"][0] == {"price_per_gram": str(PRICE), "grams": 2000, "orders": 1, "mm_grams": 0}
    assert client.get("/exchange/books/2").status_code == 404
    fills = client.get(f"/exchange/fills?trader={SELLER.address}&lot=1").json()
    assert [(f["fill_id"], f["status"], f["fee_preview"]) for f in fills] == [(5, "settled", str(PRICE * 4))]


@pytest.mark.usefixtures("market")
def test_the_book_marks_the_market_makers_share(
    client: TestClient, engine_fake: FakeEngine, db: Session
) -> None:
    """M8.6: of a level, the grams the market maker (by its actor kind) has resting there."""
    mm = "0x" + "19" * 20
    db.add(Actor(address=mm, key="mm", label="Piyasa yapıcı", hint="", anvil_index=19, kind="market_maker"))
    db.commit()
    same_price = _engine_order("0x" + "01" * 32, mm)
    same_price["remaining"] = "1500"
    elsewhere = _engine_order("0x" + "02" * 32, mm)
    elsewhere["order"]["lotId"] = "2"  # another lot's order is not this book's
    buy = _engine_order("0x" + "03" * 32, mm)
    buy["order"]["side"] = BUY  # a bid at the ask's price is the other side
    engine_fake.open[mm] = [same_price, elsewhere, buy]
    (ask,) = client.get("/exchange/books/1").json()["asks"]
    assert (ask["grams"], ask["mm_grams"]) == (2000, 1500)
    # A share larger than the level (two engine reads) is cut to the level.
    same_price["remaining"] = "9000"
    assert client.get("/exchange/books/1").json()["asks"][0]["mm_grams"] == 2000
