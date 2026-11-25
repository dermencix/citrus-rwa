"""List endpoints (M2 review): a fixed number of queries whatever the row count, and keyset pages
that together return every row exactly once."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from citrus.api.paging import NEXT_CURSOR, PAGE_MAX
from citrus.db.models import (
    Crop,
    CropFreeze,
    HalPurchase,
    HarvestReport,
    Listing,
    Lot,
    LotBalance,
    OperatorApproval,
    Orchard,
    ProducerAgreement,
    ReportEvidence,
    Scenario,
    Season,
    SellerEpoch,
    SimClockState,
    Trade,
    Tree,
    TreeOwnership,
    TreeSeason,
)
from tests.conftest import MARKETPLACE

SELLERS = [f"0x{i:040x}" for i in range(0xA0, 0xA4)]
LISTS = [
    "/trees",
    "/seasons",
    "/seasons/1/trees",
    "/reports",
    "/lots",
    "/listings",
    "/trades",
    "/hal/purchases",
]


def world(db: Session, n: int) -> None:
    """n of everything: trees (with off-chain data, an owner and two season rights), seasons with
    agreements, reports with evidence, lots with balances, tree and lot listings, trades."""
    db.add(Scenario(id=1, name="test", start_date=date(2026, 9, 1)))
    db.add(SimClockState(id=1, today=100))
    db.add(Crop(crop_id=1, code="WASHINGTON", name="Portakal", variety="Washington"))
    db.add(CropFreeze(crop_id=1, frozen=False, snapshot_count=1))
    db.add(Orchard(orchard_id=1, name="Test", location_id=7, region="Kumluca", producer_address="0x00"))
    db.flush()
    for seller in SELLERS:
        db.add(SellerEpoch(seller=seller, epoch=0))
        for token in ("tree", "harvest"):
            db.add(OperatorApproval(token=token, owner=seller, operator=MARKETPLACE, approved=True))
    for i in range(1, n + 1):
        seller = SELLERS[i % len(SELLERS)]
        db.add(Tree(tree_id=i, orchard_id=1, crop_id=1, planting_year=2012, expected_yield_kg=80))
        db.add(TreeOwnership(tree_id=i, crop_id=1, owner=seller, approved=None, updated_block=1))
        db.add(
            Season(
                season_id=i,
                crop_id=1,
                marketing_year=2025 + i,
                location_id=7,
                producer="0x01",
                window_start_day=10,
                window_end_day=20,
                plan_deadline_day=5,
                daily_capacity=10,
                shelf_life_days=30,
                storage_class=1,
                state="Open" if i % 2 else "Locked",
            )
        )
        db.add(
            ProducerAgreement(season_id=i, kind="HarvestShare", beneficiary_share_bps=5000, fixed_fee_wei=0)
        )
        for season_id in (1, 2):
            db.add(TreeSeason(season_id=season_id, tree_id=i, beneficiary=seller, planned=False))
        db.add(
            Lot(
                lot_id=i,
                lot_key=f"0x{i:064x}",
                crop_id=1,
                grade=1,
                location_id=7,
                harvest_week=14,
                storage_class=1,
                expiry_day=500,
                total_supply=10_000,
            )
        )
        db.add(LotBalance(lot_id=i, account=seller, balance=10_000))
        report_hash = f"0x{i:064x}"
        db.add(ReportEvidence(report_hash=report_hash, payload={"i": i}, created_by="0x01"))
        db.add(
            HarvestReport(
                report_id=i,
                season_id=1,
                tree_id=i,
                grams=1_000,
                grade=1,
                report_hash=report_hash,
                submitter="0x01",
                status="Pending",
            )
        )
        db.add(
            Listing(
                listing_id=i,
                seller=seller,
                asset_type="Tree" if i % 2 else "Harvest",
                token_id=i,
                remaining=1 if i % 2 else 5_000,
                price_per_unit=Decimal(10**18),
                active=True,
                created_block=1,
            )
        )
        db.add(
            Trade(
                block_number=10 + i // 3,
                log_index=i % 3,
                tx_hash=f"0x{i:064x}",
                listing_id=i,
                buyer="0x02",
                seller=seller,
                amount=1,
                total_price=Decimal(10**18),
                fee=Decimal(0),
            )
        )
        db.add(
            HalPurchase(
                block_number=10 + i // 3,
                log_index=i % 3,
                seller=seller,
                lot_id=i,
                crop_id=1,
                grade=1,
                day=100,
                grams=1_000 * i,
                total_price=Decimal(10**18),
            )
        )
    db.commit()


@contextmanager
def count_queries(engine: Engine) -> Iterator[list[str]]:
    statements: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


# The filters run in SQL too: a fixed number of queries, whatever matches.
FILTERED = [
    f"/trees?owner={SELLERS[1]}&crop=1&orchard=1",
    "/seasons?state=Open&crop=1&marketing_year=2026",
    "/reports?producer=0x0000000000000000000000000000000000000001&status=Pending&season=1",
    f"/listings?status=buyable&asset_type=Harvest&seller={SELLERS[2]}",
    "/listings?status=stale",
]


def queries_per_list(client: TestClient, engine: Engine) -> dict[str, int]:
    out = {}
    for path in LISTS + FILTERED:
        with count_queries(engine) as statements:
            assert client.get(path).status_code == 200
        out[path] = len(statements)
    return out


def test_query_count_does_not_grow_with_rows(client: TestClient, engine: Engine, db: Session) -> None:
    """`/trees` used to run five queries per tree (502 for 100 trees), listings up to eight each."""
    world(db, 3)
    small = queries_per_list(client, engine)
    from tests.conftest import truncate_all

    truncate_all(engine)
    world(db, 120)
    large = queries_per_list(client, engine)
    assert large == small, (small, large)
    assert max(large.values()) <= 12, large


def test_lists_return_full_rows(client: TestClient, db: Session) -> None:
    world(db, 4)
    tree = client.get("/trees").json()[0]
    assert (tree["tree_id"], tree["owner"], tree["crop"]["code"]) == (1, SELLERS[1], "WASHINGTON")
    assert [s["season_id"] for s in tree["seasons"]] == [1, 2]
    assert client.get("/seasons").json()[1]["agreement"]["beneficiary_share_bps"] == 5000
    assert client.get("/reports").json()[2]["evidence"] == {"i": 3}
    listings = client.get("/listings").json()
    assert [(x["asset_type"], x["fillable_amount"], x["alive"]) for x in listings[:2]] == [
        ("Tree", 1, True),
        ("Harvest", 5_000, True),
    ]
    assert listings[0]["rights"] == {
        "snapshot_count": 1,
        "included": ["2026/27", "2028/29"],
        "kept_by_seller": ["2027/28", "2029/30"],
        "frozen": False,
    }


def walk(client: TestClient, path: str, limit: int, **filters: Any) -> tuple[list[dict[str, Any]], int]:
    rows: list[dict[str, Any]] = []
    pages = 0
    params: dict[str, Any] = {**filters, "limit": limit}
    while True:
        response = client.get(path, params=params)
        assert response.status_code == 200, response.text
        pages += 1
        rows += response.json()
        cursor = response.headers.get(NEXT_CURSOR)
        if cursor is None:
            return rows, pages
        params = {**filters, "limit": limit, "after": cursor}


@pytest.mark.parametrize("path", LISTS)
def test_pages_cover_every_row_once(client: TestClient, db: Session, path: str) -> None:
    world(db, 23)
    everything = client.get(path, params={"limit": PAGE_MAX})
    assert NEXT_CURSOR not in everything.headers
    rows, pages = walk(client, path, 5)
    assert rows == everything.json()
    assert len(rows) == 23 and pages == 5


def test_exact_page_has_no_next_cursor(client: TestClient, db: Session) -> None:
    world(db, 10)
    first = client.get("/trees", params={"limit": 5})
    assert first.headers[NEXT_CURSOR] == "5"
    last = client.get("/trees", params={"limit": 5, "after": "5"})
    assert [t["tree_id"] for t in last.json()] == [6, 7, 8, 9, 10]
    assert NEXT_CURSOR not in last.headers


def test_filters_combine_with_pages(client: TestClient, db: Session) -> None:
    world(db, 12)
    db.query(Listing).filter(Listing.listing_id % 3 == 0).update({"active": False})
    db.commit()
    rows, pages = walk(client, "/listings", 4, active=True)
    assert [x["listing_id"] for x in rows] == [1, 2, 4, 5, 7, 8, 10, 11] and pages == 2
    trades, _ = walk(client, "/trades", 4, listing=7)
    assert [t["listing_id"] for t in trades] == [7]
    reports, _ = walk(client, "/reports", 4, season=1, status="Pending")
    assert len(reports) == 12
    # Hal purchases: newest first, a seller's purchases over several pages.
    purchases, pages = walk(client, "/hal/purchases", 2, seller=SELLERS[1].upper().replace("0X", "0x"))
    assert [p["lot_id"] for p in purchases] == [9, 5, 1] and pages == 2


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/trees", {"limit": 0}),
        ("/trees", {"limit": PAGE_MAX + 1}),
        ("/trees", {"after": "abc"}),
        ("/trees", {"after": "-1"}),
        ("/trees", {"after": "1-2"}),  # event cursor on an id list
        ("/trees", {"after": str(2**256)}),
        ("/trades", {"after": "12"}),  # id cursor on an event list
        ("/trades", {"after": f"{2**64}-0"}),
        ("/hal/purchases", {"limit": -1}),
        ("/hal/purchases", {"limit": 0}),
        ("/hal/purchases", {"after": "12"}),
        ("/hal/purchases", {"seller": "abc"}),
    ],
)
def test_invalid_page_parameters_are_422(client: TestClient, path: str, params: dict[str, Any]) -> None:
    assert client.get(path, params=params).status_code == 422
