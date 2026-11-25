"""`GET /exchange/candles`, `/exchange/trades`, `/exchange/index` (M8.1, ADR-0012): from the engine's
log and the operator's fills, without the engine."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import Actor, EngineLog, HarvestReport, Lot, Scenario, Season, SimClockState, SpotFill

P = 10**13  # wei per gram of 0.01 SIM/kg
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


def filled(fill: int, maker: str, taker: str, price: int, amount: int) -> dict[str, object]:
    return {
        "type": "filled",
        "fill_id": str(fill),
        "lot_id": "1",
        "maker_hash": maker,
        "taker_hash": taker,
        "maker_side": 1,
        "buyer": BUYER,
        "seller": MM,
        "amount": str(amount),
        "price_per_gram": str(price * P),
        "fee_preview": "0",
    }


def spot_fill(fill: int, taker: str, price: int, amount: int, status: str) -> SpotFill:
    return SpotFill(
        fill_id=fill,
        lot_id=1,
        maker_hash="0x2",
        taker_hash=taker,
        maker_side=1,
        buyer=BUYER,
        seller=MM,
        amount=amount,
        price_per_gram=Decimal(price * P),
        fee_preview=Decimal(0),
        status=status,
    )


@pytest.fixture
def log(db: Session) -> None:
    """Lot 1 (product 1, grade 1, 2026 season); the scenario starts on Wednesday 2 September 2026.
    The market maker rests an ask of 20 kg at 25.10. Day 3: the buyer takes 2 kg (settled). Day 5:
    3 kg (busted on chain), then 1 kg (matched, not pulled by the operator yet). Today is day 9."""
    db.add(SimClockState(id=1, today=9))
    db.add(Scenario(id=1, name="test", start_date=date(2026, 9, 2)))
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
            total_supply=40 * KG,
        )
    )
    db.add(
        Season(
            season_id=1,
            crop_id=1,
            marketing_year=2026,
            location_id=7,
            producer=MM,
            window_start_day=0,
            window_end_day=10,
            plan_deadline_day=0,
            daily_capacity=10,
            shelf_life_days=60,
            storage_class=1,
            state="Finalized",
        )
    )
    db.add(
        HarvestReport(
            report_id=1,
            season_id=1,
            tree_id=1,
            grams=40 * KG,
            grade=1,
            report_hash="0x" + "02" * 32,
            submitter=MM,
            status="Approved",
            lot_id=1,
        )
    )
    db.add(
        Actor(
            address=MM,
            key="market_maker",
            label="Piyasa yapıcı",
            hint="",
            anvil_index=19,
            kind="market_maker",
        )
    )
    events = [
        [{"type": "day_advanced", "day": 3}],
        [{"type": "lot_registered", "lot_id": "1", "expiry_day": 60}],
        [
            accepted("0x2", 0, MM, 1, 2510, 20 * KG),
            {"type": "rested", "order_hash": "0x2", "lot_id": "1", "remaining": str(20 * KG)},
        ],
        [accepted("0x3", 1, BUYER, 0, 2600, 2 * KG), filled(0, "0x2", "0x3", 2510, 2 * KG)],
        [{"type": "day_advanced", "day": 5}],
        [accepted("0x4", 2, BUYER, 0, 2600, 3 * KG), filled(1, "0x2", "0x4", 2510, 3 * KG)],
        [accepted("0x5", 3, BUYER, 0, 2600, 1 * KG), filled(2, "0x2", "0x5", 2510, 1 * KG)],
    ]
    for i, e in enumerate(events):
        db.add(
            EngineLog(
                seq=i + 1, command={}, events=e, engine_version="test", logged_at=T0 + timedelta(seconds=i)
            )
        )
    db.add(spot_fill(0, "0x3", 2510, 2 * KG, "settled"))
    db.add(spot_fill(1, "0x4", 2510, 3 * KG, "busted"))
    db.commit()


@pytest.mark.usefixtures("log")
def test_lot_candles(client: TestClient) -> None:
    r = client.get("/exchange/candles?lot=1")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["lot_id"], body["crop_id"], body["grade"], body["marketing_year"]) == (1, 1, 1, 2026)
    assert (body["interval"], body["today"]) == ("day", 9)
    three, five = body["candles"]  # the busted 3 kg are left out; days without a trade have no candle
    assert (three["day"], three["date"], three["volume"], three["pending"]) == (3, "2026-09-05", 2 * KG, 0)
    assert three["open"] == three["close"] == three["vwap"] == str(2510 * P)
    assert (five["day"], five["volume"], five["trades"], five["pending"]) == (5, 1 * KG, 1, 1)
    weeks = client.get("/exchange/candles?lot=1&interval=week").json()["candles"]
    assert [(c["day"], c["date"], c["volume"]) for c in weeks] == [
        (0, "2026-09-02", 2 * KG),
        (5, "2026-09-07", KG),
    ]
    assert "x-citrus-sync-status" in {k.lower() for k in r.headers}


@pytest.mark.usefixtures("log")
def test_product_candles_and_index(client: TestClient) -> None:
    body = client.get("/exchange/candles?crop=1&grade=1&year=2026&interval=month").json()
    (month,) = body["candles"]
    assert (body["lot_id"], body["marketing_year"], month["volume"], month["trades"], month["lots"]) == (
        None,
        2026,
        3 * KG,
        2,
        1,
    )
    assert client.get("/exchange/candles?crop=1&grade=1&year=2025").json()["candles"] == []
    idx = client.get("/exchange/index?interval=day").json()
    (product,) = idx["products"]
    assert (product["crop_id"], product["grade"], product["marketing_year"]) == (1, 1, 2026)
    assert [p["day"] for p in product["points"]] == [3, 5]


@pytest.mark.usefixtures("log")
def test_trades(client: TestClient) -> None:
    trades = client.get("/exchange/trades?lot=1").json()
    assert [(t["fill_id"], t["day"], t["status"]) for t in trades] == [(0, 3, "settled"), (2, 5, "pending")]
    first = trades[0]
    assert (first["buyer"], first["seller"], first["seller_label"], first["buyer_label"]) == (
        BUYER,
        MM,
        "Piyasa yapıcı",
        None,
    )
    assert (first["seller_kind"], first["buyer_kind"]) == ("market_maker", None)  # M8.6
    assert (first["taker_side"], first["date"], first["price_per_gram"]) == (0, "2026-09-05", str(2510 * P))
    page = client.get("/exchange/trades?crop=1&grade=1&limit=1")
    assert [t["fill_id"] for t in page.json()] == [0] and page.headers["x-next-cursor"] == "0"
    assert [t["fill_id"] for t in client.get("/exchange/trades?crop=1&grade=1&after=0").json()] == [2]


@pytest.mark.usefixtures("log")
def test_bad_requests(client: TestClient) -> None:
    assert client.get("/exchange/candles").status_code == 422  # neither lot nor product
    assert client.get("/exchange/candles?crop=1").status_code == 422  # no grade
    assert client.get("/exchange/candles?lot=1&crop=1&grade=1").status_code == 422  # both
    assert client.get("/exchange/candles?lot=9").status_code == 404
    assert client.get("/exchange/candles?lot=1&interval=hour").status_code == 422
    assert client.get("/exchange/trades?lot=9").status_code == 404


def test_an_empty_exchange(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=1))
    db.commit()
    assert client.get("/exchange/index").json() == {"interval": "day", "today": 1, "products": []}
    assert client.get("/exchange/trades?crop=1&grade=1").json() == []


@pytest.mark.usefixtures("log")
def test_the_light_reader_gives_the_same_trades_as_the_full_replay(db: Session) -> None:
    from citrus.exchange.metrics.live import live_tape, live_trades

    def key(tape: object) -> list[tuple[object, ...]]:
        return [
            (t.fill_id, t.lot_id, t.product, t.day, t.taker_side, t.price, t.amount, t.maker, t.taker)
            for t in tape.trades  # type: ignore[attr-defined]
        ]

    light, full = live_trades(db), live_tape(db)
    assert key(light) == key(full) and len(light.trades) == 3
    assert {s.fill_id: s.status for s in light.settlements} == {s.fill_id: s.status for s in full.settlements}
