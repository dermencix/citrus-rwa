from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import (
    Actor,
    Claimable,
    HalPurchase,
    Lot,
    PriceObservation,
    SimBalance,
    SimClockState,
    SimSupplyEvent,
)
from tests.conftest import FAKE_DEPLOYMENT

SIM = 10**18
AYSE = "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65"
TREASURY = "0x90f79bf6eb2c4f870365e785982e1f101e93b906"
HAL = FAKE_DEPLOYMENT.addresses["HalBuyer"].lower()


def _lot(lot_id: int, **grams: int) -> Lot:
    values = {
        "approved_grams": 0,
        "claimed_grams": 0,
        "total_supply": 0,
        "burned_grams": 0,
        "consumed_grams": 0,
    }
    values.update(grams)
    return Lot(
        lot_id=lot_id,
        lot_key=f"0x{lot_id:064x}",
        crop_id=1,
        grade=1,
        location_id=7,
        harvest_week=14,
        storage_class=1,
        expiry_day=134,
        **values,
    )


def test_stock_balances_and_counts_lost_claims_after_expiry(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=200))  # lot 1 has expired
    # 100 kg approved: 70 claimed, 30 never claimed (lost). Of the claimed: 40 to Hal, 5 wasted, 25 left.
    db.add(
        _lot(
            1,
            approved_grams=100_000,
            claimed_grams=70_000,
            total_supply=25_000,
            burned_grams=45_000,
            consumed_grams=40_000,
        )
    )
    db.add(Claimable(lot_id=1, account=AYSE, claimable=30_000, claimed=70_000))
    db.commit()

    body = client.get("/analytics/stock").json()
    assert body["total"] == {
        "approved": 100_000,
        "claimed": 70_000,
        "claimable": 0,
        "lost": 30_000,
        "circulating": 25_000,
        "consumed": 40_000,
        "wasted": 5_000,
    }
    assert [c["ok"] for c in body["checks"]] == [True, True]


def test_stock_flags_an_inconsistent_lot(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=0))
    db.add(_lot(1, approved_grams=10_000, claimed_grams=10_000, total_supply=9_000))  # 1 kg vanished
    db.commit()
    checks = client.get("/analytics/stock").json()["checks"]
    assert checks[1]["ok"] is False
    assert any(c["name"] == "parti 1" and not c["ok"] for c in checks)


def test_money_supply_groups_holders_and_balances(client: TestClient, db: Session) -> None:
    db.add(Actor(address=AYSE, key="ayse", label="Ayşe", hint="Yatırımcı", anvil_index=4))
    db.add(Actor(address=TREASURY, key="treasury", label="Hazine", hint="", anvil_index=3))
    db.add(
        SimSupplyEvent(block_number=1, log_index=0, to=AYSE, amount=Decimal(10_000 * SIM), reason="genesis")
    )
    db.add(
        SimSupplyEvent(block_number=2, log_index=0, to=HAL, amount=Decimal(5_000 * SIM), reason="hal budget")
    )
    db.add(SimBalance(account=AYSE, balance=Decimal(10_240 * SIM)))
    db.add(SimBalance(account=TREASURY, balance=Decimal(5 * SIM)))
    db.add(SimBalance(account=HAL, balance=Decimal(4_755 * SIM)))
    db.commit()

    body = client.get("/analytics/money-supply").json()
    assert body["minted_by_reason"] == {"genesis": str(10_000 * SIM), "hal budget": str(5_000 * SIM)}
    assert body["held_by_group"] == {
        "participants": str(10_240 * SIM),
        "treasury": str(5 * SIM),
        "hal": str(4_755 * SIM),
    }
    assert body["checks"][0]["ok"] is True


def test_prices_and_hal_daily(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=91))
    # Day 92 is planned but in the future: not shown (ADR-0004).
    for day, price, source in ((90, 25, "halgov"), (91, 26, "model-fill"), (92, 27, "halgov")):
        db.add(
            PriceObservation(
                crop_id=1, grade=1, day=day, price_per_gram_wei=Decimal(price * 10**15), source=source
            )
        )
    db.add(_lot(1, approved_grams=1, claimed_grams=1, total_supply=1))
    db.add(
        HalPurchase(
            block_number=5,
            log_index=1,
            seller=AYSE,
            lot_id=1,
            crop_id=1,
            grade=1,
            day=91,
            grams=10_000,
            total_price=Decimal(245 * SIM),
        )
    )
    db.commit()
    body = client.get("/analytics/prices").json()
    assert body["series"][0]["points"] == [
        {"day": 90, "price_per_gram": str(25 * 10**15), "source": "halgov"},
        {"day": 91, "price_per_gram": str(26 * 10**15), "source": "model-fill"},
    ]
    assert body["hal_daily"] == [{"day": 91, "crop_id": 1, "grams": 10_000, "total_price": str(245 * SIM)}]


def test_config_lists_actors_in_account_order(client: TestClient, db: Session) -> None:
    db.add(Actor(address=AYSE, key="ayse", label="Ayşe", hint="Yatırımcı", anvil_index=4))
    db.add(Actor(address=TREASURY, key="treasury", label="Hazine", hint="Komisyon", anvil_index=3))
    db.commit()
    assert [(a["key"], a["kind"]) for a in client.get("/config").json()["actors"]] == [
        ("treasury", None),
        ("ayse", None),
    ]
