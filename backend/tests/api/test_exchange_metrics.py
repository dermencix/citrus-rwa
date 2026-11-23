"""`GET /exchange/metrics` (M7.6.3): market quality from the engine's log and the operator's fills,
without the engine."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import Actor, EngineLog, Lot, SimClockState, SpotFill

P = 10**13
KG = 1_000
MM = "0x" + "aa" * 20
BUYER = "0x" + "bb" * 20
T0 = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


def accepted(h: str, seq: int, trader: str, side: int, price: int, amount: int) -> dict[str, object]:
    order = {
        "trader": trader,
        "side": side,
        "lotId": "1",
        "amount": str(amount),
        "pricePerGram": str(price * P),
    }
    return {"type": "accepted", "seq": seq, "order_hash": h, "order": order}


def rested(h: str, remaining: int) -> dict[str, object]:
    return {"type": "rested", "order_hash": h, "lot_id": "1", "remaining": str(remaining)}


@pytest.fixture
def log(db: Session) -> None:
    """Day 5, lot 1 of product (1, 1). The market maker quotes 24.90 / 25.10; a buyer takes 2 kg
    of the ask; the operator settles it 3 seconds later."""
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
    db.add(Actor(address=MM, key="market_maker", label="Piyasa yapıcı", hint="", anvil_index=19))
    events = [
        [{"type": "day_advanced", "day": 5}],
        [{"type": "lot_registered", "lot_id": "1", "expiry_day": 60}],
        [accepted("0x1", 0, MM, 0, 2490, 20 * KG), rested("0x1", 20 * KG)],
        [accepted("0x2", 1, MM, 1, 2510, 20 * KG), rested("0x2", 20 * KG)],
        [
            accepted("0x3", 2, BUYER, 0, 2600, 2 * KG),
            {
                "type": "filled",
                "fill_id": "0",
                "lot_id": "1",
                "maker_hash": "0x2",
                "taker_hash": "0x3",
                "maker_side": 1,
                "buyer": BUYER,
                "seller": MM,
                "amount": str(2 * KG),
                "price_per_gram": str(2510 * P),
                "fee_preview": "0",
            },
        ],
    ]
    for i, e in enumerate(events):
        db.add(
            EngineLog(
                seq=i + 1,
                command={},
                events=e,
                engine_version="test",
                logged_at=T0 + timedelta(seconds=10 * i),
            )
        )
    db.add(
        SpotFill(
            fill_id=0,
            lot_id=1,
            maker_hash="0x2",
            taker_hash="0x3",
            maker_side=1,
            buyer=BUYER,
            seller=MM,
            amount=2 * KG,
            price_per_gram=Decimal(2510 * P),
            fee_preview=Decimal(0),
            status="settled",
            seen_at=T0 + timedelta(seconds=41),
            sent_at=T0 + timedelta(seconds=42),
            settled_at=T0 + timedelta(seconds=43),
            settled_block=9,
        )
    )
    db.commit()


@pytest.mark.usefixtures("log")
def test_metrics_from_the_log(client: TestClient) -> None:
    r = client.get("/exchange/metrics?days=7")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["unit"], body["since_day"], body["today"], body["participant"]) == ("second", 0, 5, MM)
    (product,) = body["products"]
    assert (product["crop_id"], product["grade"], product["trades"]) == (1, 1, 1)
    assert product["effective_spread_bps"] == pytest.approx(80)  # 25.10 vs a mid of 25
    assert product["latency"]["match_to_settled"]["p50"] == pytest.approx(3)
    assert product["participant_presence"] is not None and product["participant_presence"] > 0.9
    assert body["lots"][0]["lot_id"] == 1
    assert body["orders"] == {"placed": 3, "cancelled": 0, "rejected": 0}
    assert "x-citrus-sync-status" in {k.lower() for k in r.headers}  # the chain state headers (Db)


@pytest.mark.usefixtures("log")
def test_filters(client: TestClient) -> None:
    assert client.get("/exchange/metrics?crop=2").json()["products"] == []
    assert client.get("/exchange/metrics?lot=9").json()["lots"] == []
    assert client.get("/exchange/metrics?days=-1").status_code == 422


def test_an_empty_exchange(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=1))
    db.commit()
    body = client.get("/exchange/metrics").json()
    assert body["products"] == [] and body["lots"] == [] and body["participant"] is None
