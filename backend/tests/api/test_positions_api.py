"""`GET /accounts/{address}/positions` (M8.5, ADR-0012): positions from the raw chain events up to
the projection's cursor, valued at the Hal's price and the engine's bids."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.api.routers.exchange import get_engine_client
from citrus.db.models import ChainEvent, HalProduct, IndexerState, Lot, SimClockState, SpotFill
from citrus.exchange.engine_client import EngineError
from citrus.exchange.positions import ZERO, hal_value

ME = "0x" + "aa" * 20
BUYER = "0x" + "bb" * 20
HAL = "0x" + "a1" * 20


def _event(
    block: int, log_index: int, contract: str, name: str, tx: int | None = None, **args: Any
) -> ChainEvent:
    return ChainEvent(
        chain_id=31337,
        block_number=block,
        block_hash="0x" + f"{block:064x}",
        tx_hash="0x" + f"{tx if tx is not None else block:064x}",
        tx_from=ME,
        log_index=log_index,
        contract=contract,
        address="0x01",
        event_name=name,
        args={k: str(v) if isinstance(v, int) else v for k, v in args.items()},
    )


def _transfer(block: int, log_index: int, lot: int, frm: str, to: str, grams: int) -> ChainEvent:
    args = {"id": lot, "value": grams, "operator": ME, "from": frm, "to": to}
    return _event(block, log_index, "CitrusHarvestToken", "TransferSingle", **args)


class Bids:
    def __init__(self) -> None:
        self.fail = False

    def book(self, lot_id: int, depth: int = 20) -> dict[str, Any] | None:
        if self.fail:
            raise EngineError(503, "engine_unavailable", "down")
        if lot_id != 1:
            return None
        return {"open": True, "bids": [{"price_per_gram": "1100", "grams": "40", "orders": 1}]}


@pytest.fixture
def bids(client: TestClient) -> Iterator[Bids]:
    fake = Bids()
    client.app.dependency_overrides[get_engine_client] = lambda: fake  # type: ignore[attr-defined]
    yield fake


@pytest.fixture
def chain(db: Session) -> None:
    """Hal: crop 1 grade 1 at 1000 wei/g, 100 g a day, slope 40%; later 1200. Day 3: ME claims
    150 g of lot 1; day 5: sells 50 g to BUYER at 1200 as the taker (600 fee). One more match is
    in the engine, not settled. An event past the projection's cursor is not counted."""
    db.add(SimClockState(id=1, today=9))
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
            total_supply=150,
        )
    )
    db.add(
        HalProduct(
            crop_id=1, grade=1, ref_price_per_gram=Decimal(1200), daily_limit_grams=100, slope_bps=4000
        )
    )
    db.add_all(
        [
            _event(
                1,
                0,
                "HalBuyer",
                "ProductConfigured",
                cropId=1,
                grade=1,
                refPricePerGram=1000,
                dailyLimitGrams=100,
                slopeBps=4000,
            ),
            _event(2, 0, "SimClock", "DayAdvanced", previousDay=0, newDay=3),
            _event(3, 0, "CitrusSeasonManager", "Claimed", lotId=1, grams=150, account=ME, recipient=ME),
            _transfer(3, 1, 1, ZERO, ME, 150),
            _event(4, 0, "SimClock", "DayAdvanced", previousDay=3, newDay=5),
            _transfer(5, 0, 1, ME, BUYER, 50),
            _event(
                5,
                1,
                "CitrusSpotSettlement",
                "Settled",
                lotId=1,
                seller=ME,
                buyer=BUYER,
                amount=50,
                pricePerGram=1200,
                fee=600,
                makerSide=0,
                makerHash="0x1",
                takerHash="0x2",
            ),
            _event(
                6,
                0,
                "HalBuyer",
                "ReferenceSynced",
                cropId=1,
                grade=1,
                day=6,
                refPricePerGram=1200,
                sourceHash="0x",
            ),
            _transfer(9, 0, 1, ME, HAL, 10),  # past the cursor
        ]
    )
    db.add(IndexerState(chain_id=31337, last_ingested_block=9, projected_block=6, projected_log_index=0))
    db.add(
        SpotFill(
            fill_id=4,
            lot_id=1,
            maker_hash="0x3",
            taker_hash="0x4",
            maker_side=0,
            buyer=BUYER,
            seller=ME,
            amount=5,
            price_per_gram=Decimal(1150),
            fee_preview=Decimal(0),
            status="matched",
        )
    )
    db.commit()


@pytest.mark.usefixtures("chain")
def test_positions_by_hand(client: TestClient, bids: Bids) -> None:
    r = client.get(f"/accounts/{ME.upper().replace('0X', '0x')}/positions")
    assert r.status_code == 200, r.text
    body = r.json()
    (p,) = body["positions"]
    claim_cost = hal_value(1000, 100, 4000, 150)  # at the claim's reference, not today's
    left = claim_cost - claim_cost * 50 // 150
    assert (p["held"], p["cost"], p["cost_known"]) == (100, str(left), True)
    assert p["realized"] == str(60_000 - 600 - claim_cost * 50 // 150)
    assert p["acquired"] == {"claim": 150} and p["disposed"] == {"spot_sell": 50}
    assert p["avg_cost_per_gram"] == str(left // 100)
    # Today: the Hal at 1200, the book's bids 40 g at 1100.
    assert p["hal_value"] == str(hal_value(1200, 100, 4000, 100))
    assert p["unrealized_hal"] == str(hal_value(1200, 100, 4000, 100) - left)
    assert (p["bid_value"], p["bid_grams"]) == (str(1100 * 40), 40)
    assert p["unrealized_bid"] == str(1100 * 40 - left * 40 // 100)
    assert body["totals"]["hal_value"] == p["hal_value"]
    assert body["pending"] == [
        {
            "fill_id": 4,
            "lot_id": 1,
            "side": "sell",
            "amount": 5,
            "price_per_gram": "1150",
            "status": "matched",
        }
    ]
    assert "x-citrus-sync-status" in {k.lower() for k in r.headers}


@pytest.mark.usefixtures("chain")
def test_without_the_engine_the_bids_are_unknown(client: TestClient, bids: Bids) -> None:
    bids.fail = True
    (p,) = client.get(f"/accounts/{ME}/positions").json()["positions"]
    assert (p["bid_value"], p["bid_grams"], p["unrealized_bid"]) == (None, None, None)
    assert p["hal_value"] is not None


def test_an_account_with_nothing(client: TestClient, db: Session, bids: Bids) -> None:
    db.add(SimClockState(id=1, today=1))
    db.commit()
    body = client.get(f"/accounts/{BUYER}/positions").json()
    assert body["positions"] == [] and body["pending"] == []
    assert body["totals"] == {"cost": "0", "realized": "0", "hal_value": "0", "unrealized_hal": "0"}
    assert client.get("/accounts/not-an-address/positions").status_code == 422


@pytest.mark.usefixtures("chain")
def test_an_expired_lot_is_worth_nothing_to_the_hal(client: TestClient, db: Session, bids: Bids) -> None:
    db.get(SimClockState, 1).today = 61  # type: ignore[union-attr]  # lot 1's last day is 60
    db.commit()
    (p,) = client.get(f"/accounts/{ME}/positions").json()["positions"]
    assert (p["lot_status"], p["hal_value"], p["bid_value"]) == ("Expired", "0", None)
    assert p["unrealized_hal"] == str(-int(p["cost"]))
