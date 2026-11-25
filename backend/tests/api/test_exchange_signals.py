"""`GET /exchange/signals` (M8.6, ADR-0012): what the exchange's bots see of a lot, from the indexed
state and the engine's book, computed with the bots' own rules (`heterogeneous.expectation`)."""

import math
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.api.routers.exchange import get_engine_client
from citrus.db.models import (
    HalProduct,
    Lot,
    OracleConfig,
    PriceFeedLatest,
    PriceFeedReport,
    SimClockState,
    SpotFill,
)
from citrus.exchange.engine_client import EngineError

BPS = 10_000
REF = 25_000  # wei/g: the Hal's reference
BID, ASK = 24_000, 24_400  # the book: mid 24,200


class Engine:
    def __init__(self) -> None:
        self.fail = False

    def book(self, lot_id: int, depth: int = 20) -> dict[str, Any] | None:
        if self.fail:
            raise EngineError(503, "engine_unavailable", "down")
        if lot_id != 1:
            return None
        return {
            "open": True,
            "bids": [{"price_per_gram": str(BID), "grams": "5000", "orders": 1}],
            "asks": [{"price_per_gram": str(ASK), "grams": "5000", "orders": 1}],
        }


@pytest.fixture
def fake(client: TestClient) -> Iterator[Engine]:
    engine = Engine()
    client.app.dependency_overrides[get_engine_client] = lambda: engine  # type: ignore[attr-defined]
    yield engine


def _report(block: int, day: int, price: int, crop: int = 1) -> PriceFeedReport:
    return PriceFeedReport(
        block_number=block,
        log_index=0,
        crop_id=crop,
        grade=1,
        day=day,
        price_per_gram=Decimal(price),
        source_hash="0x",
        signer="0x01",
        admin_override=False,
    )


@pytest.fixture
def market(db: Session) -> None:
    """Day 10. Lot 1 (crop 1, grade 1, until day 60); the Hal at 25,000 wei/g; the feed rose 5%
    from day 8 to day 10 (and 10% from day 6, outside the chartist's 4 days); two settled trades at
    24,000 and a matched one after them."""
    db.add(SimClockState(id=1, today=10))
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
    db.add(
        HalProduct(
            crop_id=1, grade=1, ref_price_per_gram=Decimal(REF), daily_limit_grams=100_000, slope_bps=4000
        )
    )
    db.add_all(
        [
            _report(1, 6, REF * 90 // 100),
            _report(2, 8, REF * 95 // 100),
            _report(3, 10, REF),
            _report(4, 10, 99_999, crop=2),  # another product
        ]
    )
    for fill_id, status in ((1, "settled"), (2, "settled"), (3, "matched")):
        db.add(
            SpotFill(
                fill_id=fill_id,
                lot_id=1,
                maker_hash=f"0x{fill_id}",
                taker_hash=f"0x{fill_id}{fill_id}",
                maker_side=1,
                buyer="0xb",
                seller="0xa",
                amount=1_000,
                price_per_gram=Decimal(24_000 if status == "settled" else 30_000),
                fee_preview=Decimal(0),
                status=status,
            )
        )
    db.commit()


@pytest.mark.usefixtures("market")
def test_signals_by_hand(client: TestClient, fake: Engine) -> None:
    r = client.get("/exchange/signals?lot=1")
    assert r.status_code == 200, r.text
    body = r.json()
    mid = (BID + ASK) // 2
    assert (body["available"], body["anchor"], body["anchor_source"], body["mid"], body["mid_source"]) == (
        True,
        str(REF),
        "hal",
        str(mid),
        "book",
    )
    assert (body["engine_up"], body["book_open"], body["trades_seen"], body["history_days"]) == (
        True,
        True,
        2,  # the matched fill is not settled yet
        2,  # days 8 and 10
    )
    assert (body["forecast_bps"], body["label"], body["params"]) == (None, "simulation", "presets")
    assert body["trend_window_days"] == 4
    rows = {s["strategy"]: s for s in body["strategies"]}
    # Fundamentalist: w_f = 10,000, w_n = 1,000; (F − p)/p = 800/24,200.
    f = rows["fundamentalist"]
    assert f["fundamental_bps"] == pytest.approx(round(BPS * (REF - mid) / mid / 11_000 * BPS, 2))
    assert (f["chartist_bps"], f["min_edge_bps"], f["direction"]) == (0, 200, "buy")  # ≈ 300 bps
    # Chartist: the reference's daily log change over days 8–10, averaged with the flat trades.
    trend = math.log(REF / (REF * 95 // 100)) / 2 / 2
    c = rows["chartist"]
    assert c["trend_bps_per_day"] == pytest.approx(round(trend * BPS, 2))
    assert c["chartist_bps"] == pytest.approx(round(BPS * trend * 5 / 11_000 * BPS, 2))
    assert (c["fundamental_bps"], c["direction"]) == (0, "buy")
    # Informed: without a forecast its value is the reference, as the fundamentalist's.
    assert rows["informed"]["fundamental"] == str(REF)
    assert body["market_maker"] == {
        "anchor": str(REF),
        "half_spread_bps": 150,
        "level_step_bps": 100,
        "levels": 3,
    }


@pytest.mark.usefixtures("market")
def test_without_the_engine_there_is_no_book(client: TestClient, fake: Engine) -> None:
    fake.fail = True
    body = client.get("/exchange/signals?lot=1").json()
    assert (body["engine_up"], body["book_open"], body["mid"], body["mid_source"]) == (
        False,
        False,
        "24000",  # the last settled trade
        "trade",
    )


@pytest.mark.usefixtures("market")
def test_the_feed_stands_in_for_the_hal_only_while_fresh(
    client: TestClient, fake: Engine, db: Session
) -> None:
    db.delete(db.get(HalProduct, (1, 1)))
    db.add(PriceFeedLatest(crop_id=1, grade=1, price_per_gram=Decimal(REF), day=8, source_hash="0x"))
    db.add(OracleConfig(id=1, heartbeat_days=2))
    db.commit()
    body = client.get("/exchange/signals?lot=1").json()
    assert (body["available"], body["anchor_source"]) == (True, "feed")
    db.get(OracleConfig, 1).heartbeat_days = 1  # type: ignore[union-attr]  # day 8 is stale on day 10
    db.commit()
    body = client.get("/exchange/signals?lot=1").json()
    assert (body["available"], body["reason"], body["strategies"]) == (False, "no_anchor", [])


@pytest.mark.usefixtures("market")
def test_a_closed_lot_and_bad_requests(client: TestClient, fake: Engine, db: Session) -> None:
    db.get(SimClockState, 1).today = 61  # type: ignore[union-attr]  # lot 1's last day is 60
    db.commit()
    body = client.get("/exchange/signals?lot=1").json()
    assert (body["available"], body["reason"], body["anchor"]) == (False, "lot_closed", str(REF))
    assert client.get("/exchange/signals?lot=2").status_code == 404
    assert client.get("/exchange/signals").status_code == 422
