from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import (
    Crop,
    HarvestReport,
    Listing,
    Lot,
    LotBalance,
    OperatorApproval,
    Orchard,
    Scenario,
    SimBalance,
    SimClockState,
    Tree,
    TreeOwnership,
)
from citrus.metadata.store import publish_all
from tests.conftest import MARKETPLACE

AYSE = "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65"


def seed(db: Session, *, today: int = 100) -> None:
    from datetime import date

    db.add(Scenario(id=1, name="test", start_date=date(2026, 9, 1)))
    db.add(SimClockState(id=1, today=today))
    db.add(Crop(crop_id=1, code="WASHINGTON", name="Portakal", variety="Washington"))
    db.add(
        Orchard(
            orchard_id=1, name="Kumluca Bahçesi", location_id=7, region="Kumluca", producer_address="0x00"
        )
    )
    db.flush()
    db.add(Tree(tree_id=1, orchard_id=1, crop_id=1, planting_year=2012, expected_yield_kg=80))
    db.add(TreeOwnership(tree_id=1, crop_id=1, owner=AYSE, approved=None, updated_block=1))
    db.add(SimBalance(account=AYSE, balance=Decimal(9_542_500) * 10**15))
    db.add(
        Lot(
            lot_id=1,
            lot_key="0x" + "aa" * 32,
            crop_id=1,
            grade=1,
            location_id=7,
            harvest_week=14,
            storage_class=1,
            expiry_day=134,
            total_supply=51_429,
            approved_grams=51_429,
            claimed_grams=51_429,
        )
    )
    db.add(
        HarvestReport(
            report_id=1,
            season_id=1,
            tree_id=1,
            grams=51_429,
            grade=1,
            report_hash="0x" + "bb" * 32,
            submitter="0x01",
            status="Approved",
            lot_id=1,
        )
    )
    db.add(LotBalance(lot_id=1, account=AYSE, balance=20_000))
    db.add(
        Listing(
            listing_id=1,
            seller=AYSE,
            asset_type="Harvest",
            token_id=1,
            remaining=30_000,
            price_per_unit=Decimal(25 * 10**15),
            active=True,
            created_block=5,
        )
    )
    db.commit()


def test_wei_amounts_are_strings_and_clock_has_date(client: TestClient, db: Session) -> None:
    seed(db)
    assert client.get("/clock").json() == {"day": 100, "date": "2026-12-10"}
    portfolio = client.get(f"/accounts/{AYSE.upper().replace('0X', '0x')}/portfolio").json()
    assert portfolio["sim_balance"] == "9542500000000000000000"
    assert portfolio["trees"] == [1]
    assert portfolio["lots"] == [{"lot_id": 1, "balance": 20_000, "status": "Active"}]


def test_listing_fillable_needs_approval_and_is_capped_by_balance(client: TestClient, db: Session) -> None:
    seed(db)
    assert client.get("/listings/1").json()["fillable_amount"] == 0  # marketplace not approved

    db.add(OperatorApproval(token="harvest", owner=AYSE, operator=MARKETPLACE, approved=True))
    db.commit()
    listing = client.get("/listings/1").json()
    assert listing["price_per_unit"] == "25000000000000000"
    assert listing["fillable_amount"] == 20_000  # listed 30 kg but holds only 20 kg


def test_expired_lot_is_not_fillable(client: TestClient, db: Session) -> None:
    seed(db, today=135)
    db.add(OperatorApproval(token="harvest", owner=AYSE, operator=MARKETPLACE, approved=True))
    db.commit()
    assert client.get("/lots/1").json()["status"] == "Expired"
    assert client.get("/listings/1").json()["fillable_amount"] == 0


def test_lot_detail_has_provenance(client: TestClient, db: Session) -> None:
    seed(db)
    lot = client.get("/lots/1").json()
    assert lot["provenance"] == [{"report_id": 1, "season_id": 1, "tree_id": 1, "grams": 51_429}]
    assert lot["holders"] == [{"account": AYSE, "balance": 20_000}]


def test_metadata_endpoints(client: TestClient, db: Session) -> None:
    seed(db)
    publish_all(db, "http://api.test")
    db.commit()
    tree = client.get("/metadata/v1/trees/1.json")
    assert tree.status_code == 200
    assert tree.json()["name"] == "TREE-0001"
    assert {"trait_type": "Bahçe", "value": "Kumluca Bahçesi"} in tree.json()["attributes"]

    hex_id = format(1, "064x")
    lot = client.get(f"/metadata/v1/lots/{hex_id}.json")
    assert lot.status_code == 200
    assert lot.json()["properties"]["storage"] == "Soğuk depo"
    assert client.get("/metadata/v1/lots/1.json").json() == lot.json()

    assert client.get("/metadata/v1/trees/2.json").status_code == 404
    assert client.get("/metadata/v1/trees/abc.json").status_code == 404


def test_invalid_address_is_rejected(client: TestClient, db: Session) -> None:
    assert client.get("/accounts/not-an-address/portfolio").status_code == 422
