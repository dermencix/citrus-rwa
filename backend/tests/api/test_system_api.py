from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, Crop, HarvestReport, IndexerState
from tests.conftest import FAKE_DEPLOYMENT


def _event(block: int, log_index: int) -> ChainEvent:
    return ChainEvent(
        chain_id=31337,
        block_number=block,
        block_hash="0x" + "00" * 32,
        tx_hash="0x" + f"{block:064x}",
        tx_from="0x01",
        log_index=log_index,
        contract="SimClock",
        address="0x02",
        event_name="DayAdvanced",
        args={},
    )


def test_config_exposes_addresses_and_siwe(client: TestClient) -> None:
    body = client.get("/config").json()
    assert body["chain_id"] == 31337
    assert body["contracts"]["CitrusMarketplace"] == FAKE_DEPLOYMENT.addresses["CitrusMarketplace"].lower()
    assert body["siwe_domain"] == "localhost:5173"


def test_crops_are_listed(client: TestClient, db: Session) -> None:
    db.add(Crop(crop_id=2, code="VALENCIA", name="Portakal", variety="Valencia"))
    db.add(Crop(crop_id=1, code="WASHINGTON", name="Portakal", variety="Washington"))
    db.commit()
    assert [c["code"] for c in client.get("/crops").json()] == ["WASHINGTON", "VALENCIA"]


def test_synced_block_waits_for_projection(client: TestClient, db: Session) -> None:
    db.add(_event(5, 0))
    db.add(_event(7, 2))
    db.add(IndexerState(chain_id=31337, last_ingested_block=9, projected_block=5, projected_log_index=0))
    db.commit()
    # Block 7 is ingested but not projected yet: read models are only current up to block 5.
    assert client.get("/indexer/status").json()["synced_block"] == 5

    state = db.get(IndexerState, 31337)
    assert state is not None
    state.projected_block, state.projected_log_index = 7, 2
    db.commit()
    assert client.get("/indexer/status").json()["synced_block"] == 9


def test_reports_filter_by_status(client: TestClient, db: Session) -> None:
    for report_id, status in ((1, "Approved"), (2, "Pending"), (3, "Rejected")):
        db.add(
            HarvestReport(
                report_id=report_id,
                season_id=1,
                tree_id=report_id,
                grams=1,
                grade=1,
                report_hash="0x" + f"{report_id:064x}",
                submitter="0x01",
                status=status,
            )
        )
    db.commit()
    assert [r["report_id"] for r in client.get("/reports", params={"status": "Pending"}).json()] == [2]
    assert len(client.get("/reports").json()) == 3
    assert client.get("/reports", params={"status": "Bogus"}).status_code == 422
