"""Service fees in the API (M11.2, ADR-0013): tree-season fee fields, the account's fees per season,
the forfeited share on reports, the money supply line and the tree history."""

from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import (
    ChainEvent,
    Crop,
    HarvestReport,
    IndexerState,
    Orchard,
    ProducerAgreement,
    Season,
    SimClockState,
    Tree,
    TreeSeason,
)

AYSE = "0x" + "aa" * 20
MEHMET = "0x" + "bb" * 20
PRODUCER = "0x" + "70" * 20
FEE = 100 * 10**18


def _season(season_id: int, crop_id: int, state: str, kind: str, fee: int) -> list[Any]:
    return [
        Season(
            season_id=season_id,
            crop_id=crop_id,
            marketing_year=2026,
            location_id=7,
            producer=PRODUCER,
            window_start_day=90,
            window_end_day=120,
            plan_deadline_day=80,
            daily_capacity=2,
            shelf_life_days=30,
            storage_class=1,
            state=state,
            tree_count=0,
            snapshotted=0,
            planned=0,
            approved=0,
        ),
        ProducerAgreement(
            season_id=season_id,
            kind=kind,
            beneficiary_share_bps=10_000 if kind == "FixedFee" else 7_000,
            fixed_fee_wei=Decimal(fee),
        ),
    ]


def _seed(db: Session, *, today: int = 70, hybrid_state: str = "Locked") -> None:
    """Season 1 hybrid: Ayse's trees 1 (paid by Mehmet), 2 (unpaid), Mehmet's 3, the producer's 4.
    Season 2 harvest share: Ayse's tree 5 (no fee). Season 3 fixed fee, Harvesting: Ayse's tree 6
    unpaid and forfeited."""
    db.add(SimClockState(id=1, today=today))
    db.add_all(_season(1, 1, hybrid_state, "Hybrid", FEE))
    db.add_all(_season(2, 2, "Locked", "HarvestShare", 0))
    db.add_all(_season(3, 3, "Harvesting", "FixedFee", 2 * FEE))
    rows = [
        (1, 1, AYSE, FEE, MEHMET, None),
        (1, 2, AYSE, FEE, None, None),
        (1, 3, MEHMET, FEE, None, None),
        (1, 4, PRODUCER, 0, None, None),
        (2, 5, AYSE, 0, None, None),
        (3, 6, AYSE, 2 * FEE, None, 40_000),
    ]
    for season_id, tree_id, beneficiary, fee, payer, forfeited in rows:
        db.add(
            TreeSeason(
                season_id=season_id,
                tree_id=tree_id,
                beneficiary=beneficiary,
                planned=False,
                fee_wei=Decimal(fee),
                fee_payer=payer,
                fee_paid_block=12 if payer else None,
                forfeited_grams=forfeited,
            )
        )
    db.commit()


def test_tree_seasons_carry_the_fee(client: TestClient, db: Session) -> None:
    _seed(db)
    trees = {t["tree_id"]: t for t in client.get("/seasons/1/trees").json()}
    assert (
        trees[1].items()
        >= {
            "fee_wei": str(FEE),
            "fee_due_wei": "0",
            "fee_paid": True,
            "fee_payer": MEHMET,
            "forfeited_grams": None,
        }.items()
    )
    assert (trees[2]["fee_due_wei"], trees[2]["fee_paid"]) == (str(FEE), False)
    assert (trees[4]["fee_wei"], trees[4]["fee_due_wei"]) == ("0", "0")  # the producer's own tree
    season = client.get("/seasons/1").json()
    assert season["agreement"] == {
        "kind": "Hybrid",
        "beneficiary_share_bps": 7_000,
        "fixed_fee_wei": str(FEE),
    }


def test_account_fees_are_grouped_per_season(client: TestClient, db: Session) -> None:
    _seed(db)
    body = client.get(f"/accounts/{AYSE}/service-fees").json()
    # The harvest-share season has no fee-bearing tree, so it is not listed.
    assert [s["season_id"] for s in body] == [1, 3]
    hybrid, fixed = body
    assert (
        hybrid.items()
        >= {
            "label": "2026/27",
            "state": "Locked",
            "producer": PRODUCER,
            "plan_deadline_day": 80,
            "fee_wei": str(FEE),
            "payable": True,
            "days_left": 10,
            "due_wei": str(FEE),
            "paid_wei": str(FEE),
        }.items()
    )
    assert hybrid["trees"] == [
        {"tree_id": 1, "fee_due_wei": "0", "fee_payer": MEHMET, "forfeited_grams": None},
        {"tree_id": 2, "fee_due_wei": str(FEE), "fee_payer": None, "forfeited_grams": None},
    ]
    assert (fixed["payable"], fixed["days_left"], fixed["due_wei"]) == (False, None, str(2 * FEE))
    assert fixed["trees"][0]["forfeited_grams"] == 40_000
    # Mehmet's own fee-bearing tree only; the producer owes nothing.
    assert [
        t["tree_id"] for s in client.get(f"/accounts/{MEHMET}/service-fees").json() for t in s["trees"]
    ] == [3]
    assert client.get(f"/accounts/{PRODUCER}/service-fees").json() == []


@pytest.mark.parametrize(
    ("today", "state", "payable", "days_left"),
    [
        (79, "Locked", True, 1),
        (80, "Locked", True, 0),
        (81, "Locked", False, None),
        (70, "Harvesting", False, None),
    ],
)
def test_fees_are_payable_until_the_deadline_while_locked(
    client: TestClient, db: Session, today: int, state: str, payable: bool, days_left: int | None
) -> None:
    _seed(db, today=today, hybrid_state=state)
    hybrid = client.get(f"/accounts/{AYSE}/service-fees").json()[0]
    assert (hybrid["payable"], hybrid["days_left"]) == (payable, days_left)


def test_reports_show_the_forfeited_share(client: TestClient, db: Session) -> None:
    _seed(db)
    db.add(
        HarvestReport(
            report_id=1,
            season_id=3,
            tree_id=6,
            grams=40_000,
            grade=1,
            report_hash="0x" + "01" * 32,
            submitter=PRODUCER,
            status="Approved",
            lot_id=None,
            beneficiary_grams=0,
            producer_grams=40_000,
            forfeited_grams=40_000,
        )
    )
    db.commit()
    report = client.get("/reports/1").json()
    assert (report["beneficiary_grams"], report["producer_grams"], report["forfeited_grams"]) == (
        0,
        40_000,
        40_000,
    )


def test_money_supply_counts_the_fees_that_changed_hands(client: TestClient, db: Session) -> None:
    _seed(db)
    assert client.get("/analytics/money-supply").json()["service_fees_paid"] == str(FEE)


def _event(block: int, log_index: int, name: str, **args: Any) -> ChainEvent:
    return ChainEvent(
        chain_id=31337,
        block_number=block,
        block_hash="0x" + f"{block:064x}",
        tx_hash="0x" + f"{block * 100 + log_index:064x}",
        tx_from=AYSE,
        log_index=log_index,
        contract="CitrusSeasonManager",
        address="0x01",
        event_name=name,
        args=args,
    )


def test_tree_history_shows_the_payment_and_the_forfeit(client: TestClient, db: Session) -> None:
    db.add(Crop(crop_id=1, code="VALENCIA", name="Portakal", variety="Valencia"))
    db.add(Orchard(orchard_id=1, name="Test", location_id=7, region="Kumluca", producer_address="0x00"))
    db.add(Tree(tree_id=7, orchard_id=1, crop_id=1, planting_year=2012, expected_yield_kg=80))
    db.add_all(
        [
            _event(1, 0, "BeneficiaryRecorded", seasonId="1", treeId="7", beneficiary=AYSE),
            _event(
                2,
                0,
                "ServiceFeePaid",
                seasonId="1",
                treeId="7",
                payer=AYSE,
                producer=PRODUCER,
                amount=str(FEE),
            ),
            _event(
                2,
                1,
                "ServiceFeePaid",
                seasonId="1",
                treeId="70",
                payer=AYSE,
                producer=PRODUCER,
                amount=str(FEE),
            ),
            _event(
                3, 0, "ShareForfeited", reportId="4", seasonId="2", treeId="7", beneficiary=AYSE, grams="900"
            ),
        ]
    )
    db.add(IndexerState(chain_id=31337, last_ingested_block=3, projected_block=3, projected_log_index=0))
    db.commit()
    body = client.get("/trees/7/history").json()
    assert [e["event"] for e in body] == ["BeneficiaryRecorded", "ServiceFeePaid", "ShareForfeited"]
    assert body[2]["links"].items() >= {"tree_id": 7, "season_id": 2, "report_id": 4}.items()
