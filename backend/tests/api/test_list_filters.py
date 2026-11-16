"""List filters for real use (trees by owner/crop/orchard, seasons by state/crop/year, reports by
producer/season/status, listings by type/seller/status) and the listing status: what is buyable
now versus merely an open on-chain record."""

import itertools
from decimal import Decimal
from typing import Any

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
    Season,
    SellerEpoch,
    SimClockState,
    TreeOwnership,
)
from tests.api.test_lists import SELLERS, walk, world
from tests.conftest import MARKETPLACE

TODAY = 100


def ids(rows: list[dict[str, Any]], key: str) -> list[int]:
    return [r[key] for r in rows]


def test_trees_by_owner_crop_and_orchard(client: TestClient, db: Session) -> None:
    world(db, 12)
    db.add(Crop(crop_id=2, code="VALENCIA", name="Portakal", variety="Valencia"))
    db.add(Orchard(orchard_id=2, name="Other", location_id=8, region="Kumluca", producer_address="0x00"))
    db.flush()
    db.query(TreeOwnership).filter(TreeOwnership.tree_id.in_([3, 7])).update({"crop_id": 2})
    # Minted on chain but not in the registry.
    db.add(TreeOwnership(tree_id=99, crop_id=2, owner=SELLERS[3], approved=None, updated_block=1))
    db.commit()
    owned, _ = walk(client, "/trees", 2, owner="0x" + SELLERS[3][2:].upper())
    assert ids(owned, "tree_id") == [3, 7, 11, 99]  # addresses match case-insensitively
    valencia, _ = walk(client, "/trees", 2, crop=2)
    assert ids(valencia, "tree_id") == [3, 7, 99]
    both, _ = walk(client, "/trees", 2, owner=SELLERS[3], crop=1)
    assert ids(both, "tree_id") == [11]
    in_orchard, _ = walk(client, "/trees", 5, orchard=1)
    assert ids(in_orchard, "tree_id") == list(range(1, 13))  # tree 99 has no registry row
    assert client.get("/trees", params={"orchard": 2}).json() == []
    assert client.get("/trees", params={"owner": "nope"}).status_code == 422


def test_seasons_by_state_crop_and_year(client: TestClient, db: Session) -> None:
    world(db, 6)
    open_seasons, _ = walk(client, "/seasons", 2, state="Open")
    assert ids(open_seasons, "season_id") == [1, 3, 5]
    assert ids(client.get("/seasons", params={"marketing_year": 2028}).json(), "season_id") == [3]
    assert client.get("/seasons", params={"crop": 2}).json() == []
    assert client.get("/seasons", params={"state": "Sleeping"}).status_code == 422


def test_reports_by_producer_season_status_and_tree(client: TestClient, db: Session) -> None:
    world(db, 6)
    db.query(Season).filter(Season.season_id == 2).update({"producer": SELLERS[0]})
    db.query(Season).filter(Season.season_id != 2).update({"producer": SELLERS[1]})
    db.query(HarvestReport).filter(HarvestReport.report_id.in_([2, 4])).update({"season_id": 2})
    db.query(HarvestReport).filter(HarvestReport.report_id == 4).update({"status": "Approved"})
    db.commit()
    mine, _ = walk(client, "/reports", 1, producer=SELLERS[0])
    assert ids(mine, "report_id") == [2, 4]
    pending, _ = walk(client, "/reports", 1, producer=SELLERS[0], status="Pending")
    assert ids(pending, "report_id") == [2]
    assert ids(client.get("/reports", params={"tree": 5}).json(), "report_id") == [5]
    others = client.get("/reports", params={"producer": SELLERS[1], "season": 1}).json()
    assert ids(others, "report_id") == [1, 3, 5, 6]


def _listing_world(db: Session) -> None:
    """Every combination of the states that decide a listing's status, one listing each with its
    own seller and token so they do not interfere."""
    db.add(SimClockState(id=1, today=TODAY))
    listing_id = 0
    for active, expired, old_epoch, moved, owns, approval in itertools.product([True, False], repeat=6):
        listing_id += 1
        seller = f"0x{0xB000 + listing_id:040x}"
        db.add(SellerEpoch(seller=seller, epoch=1))
        db.add(
            TreeOwnership(
                tree_id=listing_id,
                crop_id=1,
                owner=seller if owns else "0x" + "ee" * 20,
                # Both ways of approving the marketplace: the token approval and approval for all.
                approved=MARKETPLACE if approval and listing_id % 2 else None,
                updated_block=1,
                transfer_count=3 if moved else 2,
            )
        )
        if approval and listing_id % 2 == 0:
            db.add(OperatorApproval(token="tree", owner=seller, operator=MARKETPLACE, approved=True))
        db.add(
            Listing(
                listing_id=listing_id,
                seller=seller,
                asset_type="Tree",
                token_id=listing_id,
                remaining=1,
                price_per_unit=Decimal(1),
                active=active,
                created_block=1,
                valid_until_day=TODAY - 1 if expired else TODAY,
                epoch=0 if old_epoch else 1,
                tree_transfers=2,
            )
        )
    for active, expired, old_epoch, lot_expired, balance, approval, empty in itertools.product(
        [True, False], repeat=7
    ):
        listing_id += 1
        seller = f"0x{0xB000 + listing_id:040x}"
        db.add(SellerEpoch(seller=seller, epoch=1))
        db.add(
            Lot(
                lot_id=listing_id,
                lot_key=f"0x{listing_id:064x}",
                crop_id=1,
                grade=1,
                location_id=7,
                harvest_week=14,
                storage_class=1,
                expiry_day=TODAY - 1 if lot_expired else TODAY,
                total_supply=10_000,
            )
        )
        if balance:
            db.add(LotBalance(lot_id=listing_id, account=seller, balance=700))
        db.add(OperatorApproval(token="harvest", owner=seller, operator=MARKETPLACE, approved=approval))
        db.add(
            Listing(
                listing_id=listing_id,
                seller=seller,
                asset_type="Harvest",
                token_id=listing_id,
                remaining=0 if empty else 500,
                price_per_unit=Decimal(1),
                active=active,
                created_block=1,
                valid_until_day=TODAY - 1 if expired else TODAY,
                epoch=0 if old_epoch else 1,
            )
        )
    db.commit()


def test_listing_status_filter_agrees_with_the_listing_view(client: TestClient, db: Session) -> None:
    """SQL filter and Python view classify every combination the same way, and the status follows
    from `active`, `alive` and `fillable_amount`."""
    _listing_world(db)
    everything, _ = walk(client, "/listings", 1000)
    assert len(everything) == 64 + 128
    rules = {
        "closed": lambda x: not x["active"],
        "dead": lambda x: x["active"] and not x["alive"],
        "stale": lambda x: x["alive"] and x["fillable_amount"] == 0,
        "buyable": lambda x: x["fillable_amount"] > 0,
    }
    seen: set[int] = set()
    for status, rule in rules.items():
        assert all(rule(x) == (x["status"] == status) for x in everything), status
        filtered, _ = walk(client, "/listings", 7, status=status)
        assert ids(filtered, "listing_id") == [x["listing_id"] for x in everything if x["status"] == status]
        seen |= set(ids(filtered, "listing_id"))
    assert len(seen) == len(everything)  # the four statuses split every listing
    buyable = [x for x in everything if x["status"] == "buyable"]
    assert {x["asset_type"] for x in buyable} == {"Tree", "Harvest"}
    assert all(x["fillable_amount"] == (1 if x["asset_type"] == "Tree" else 500) for x in buyable)


def test_listings_by_type_token_and_seller(client: TestClient, db: Session) -> None:
    world(db, 8)
    lots, _ = walk(client, "/listings", 2, asset_type="Harvest")
    assert ids(lots, "listing_id") == [2, 4, 6, 8]
    tree_3 = client.get("/listings", params={"asset_type": "Tree", "token": 3}).json()
    assert ids(tree_3, "listing_id") == [3]
    by_seller, _ = walk(client, "/listings", 1, seller=SELLERS[1], status="buyable")
    assert ids(by_seller, "listing_id") == [1, 5]
    assert client.get("/listings", params={"status": "open"}).status_code == 422
    assert client.get("/listings", params={"asset_type": "Car"}).status_code == 422


def test_status_filter_repeats(client: TestClient, db: Session) -> None:
    """`status=buyable&status=stale` is every alive listing, the market's view."""
    _listing_world(db)
    everything, _ = walk(client, "/listings", 1000)
    alive, _ = walk(client, "/listings", 9, status=["buyable", "stale"])
    assert ids(alive, "listing_id") == [x["listing_id"] for x in everything if x["alive"]]
