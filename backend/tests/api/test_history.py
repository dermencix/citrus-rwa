"""Tree and lot history (`api/history.py`): only events the projections include, in chain order,
with the simulation day and links to the objects they point to."""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.api.history import links
from citrus.db.models import ChainEvent, Crop, IndexerState, Lot, Orchard, Tree

OWNER = "0x" + "aa" * 20


def _event(block: int, log_index: int, contract: str, name: str, **args: Any) -> ChainEvent:
    return ChainEvent(
        chain_id=31337,
        block_number=block,
        block_hash="0x" + f"{block:064x}",
        tx_hash="0x" + f"{block * 100 + log_index:064x}",
        tx_from=OWNER,
        log_index=log_index,
        contract=contract,
        address="0x01",
        event_name=name,
        args=args,
    )


def _seed(db: Session, *, projected: tuple[int, int]) -> None:
    db.add(Crop(crop_id=1, code="VALENCIA", name="Portakal", variety="Valencia"))
    db.add(Orchard(orchard_id=1, name="Test", location_id=7, region="Kumluca", producer_address="0x00"))
    db.add(Tree(tree_id=7, orchard_id=1, crop_id=1, planting_year=2012, expected_yield_kg=80))
    db.add_all(
        [
            _event(1, 0, "CitrusTreeNFT", "TreeMinted", to=OWNER, treeId="7", cropId="1"),
            _event(
                1, 1, "CitrusTreeNFT", "Transfer", **{"from": "0x" + "00" * 20, "to": OWNER, "tokenId": "7"}
            ),
            _event(2, 0, "SimClock", "DayAdvanced", previousDay="0", newDay="5"),
            _event(
                3,
                0,
                "CitrusSeasonManager",
                "BeneficiaryRecorded",
                seasonId="1",
                treeId="7",
                beneficiary=OWNER,
            ),
            _event(3, 1, "CitrusSeasonManager", "HarvestDayChosen", seasonId="1", treeId="70", day="9"),
            _event(4, 0, "CitrusSeasonManager", "HarvestDayChosen", seasonId="1", treeId="7", day="9"),
        ]
    )
    db.add(
        IndexerState(
            chain_id=31337,
            last_ingested_block=4,
            projected_block=projected[0],
            projected_log_index=projected[1],
        )
    )
    db.commit()


def test_tree_history_is_in_chain_order_with_days_and_links(client: TestClient, db: Session) -> None:
    _seed(db, projected=(4, 0))
    body = client.get("/trees/7/history").json()
    # The mint's Transfer repeats TreeMinted; tree 70 is another tree.
    assert [(e["event"], e["day"]) for e in body] == [
        ("TreeMinted", 0),
        ("BeneficiaryRecorded", 5),
        ("HarvestDayChosen", 5),
    ]
    assert body[1]["links"] == {
        "tree_id": 7,
        "season_id": 1,
        "lot_id": None,
        "report_id": None,
        "listing_id": None,
    }
    assert body[1]["tx_hash"] == "0x" + f"{300:064x}" and body[1]["block_number"] == 3


def test_history_never_runs_ahead_of_the_projections(client: TestClient, db: Session) -> None:
    _seed(db, projected=(3, 0))  # block 4 ingested, not projected yet
    response = client.get("/trees/7/history")
    assert [e["event"] for e in response.json()] == ["TreeMinted", "BeneficiaryRecorded"]
    assert response.headers["X-Citrus-As-Of-Block"] == "3"


def test_unknown_objects_are_404(client: TestClient, db: Session) -> None:
    assert client.get("/trees/7/history").status_code == 404
    assert client.get("/lots/1/history").status_code == 404
    db.add(
        Lot(
            lot_id=1,
            lot_key="0x" + "00" * 32,
            crop_id=1,
            grade=1,
            location_id=7,
            harvest_week=14,
            storage_class=1,
            expiry_day=99,
            approved_grams=0,
            claimed_grams=0,
            total_supply=0,
            burned_grams=0,
            consumed_grams=0,
        )
    )
    db.commit()
    assert client.get("/lots/1/history").json() == []


def test_links_follow_the_contract() -> None:
    assert links("CitrusTreeNFT", "Transfer", {"tokenId": "3"}).tree_id == 3
    assert links("CitrusHarvestToken", "TransferSingle", {"id": "4"}).lot_id == 4
    tree_listing = links("CitrusMarketplace", "Listed", {"listingId": "2", "assetType": "0", "tokenId": "3"})
    lot_listing = links("CitrusMarketplace", "Listed", {"listingId": "2", "assetType": "1", "tokenId": "3"})
    assert (tree_listing.tree_id, tree_listing.lot_id, tree_listing.listing_id) == (3, None, 2)
    assert (lot_listing.tree_id, lot_listing.lot_id) == (None, 3)
    approved = links("CitrusSeasonManager", "ReportApproved", {"reportId": "5", "lotId": "1"})
    assert (approved.report_id, approved.lot_id) == (5, 1)
