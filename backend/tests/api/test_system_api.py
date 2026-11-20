from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.data.specs import MarketSeriesSpec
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


def test_crops_say_which_market_their_prices_stand_for(client: TestClient, db: Session) -> None:
    source = MarketSeriesSpec(products=("PORTAKAL",)).describe()
    note = "Kan portakalı için ulusal portakal fiyatı kullanılıyor."
    db.add(
        Crop(
            crop_id=3,
            code="BLOOD_ORANGE",
            name="Kan portakalı",
            variety="Moro",
            market_source=source,
            market_note=note,
        )
    )
    db.add(Crop(crop_id=1, code="WASHINGTON", name="Portakal", variety="Washington"))
    db.commit()
    plain, blood = client.get("/crops").json()
    assert (plain["market_source"], plain["market_note"]) == (None, None)  # no real-data mapping
    assert blood["market_source"] == "hal.gov.tr ulusal ortalaması: PORTAKAL (tüm çeşitler)"
    assert blood["market_note"] == note


def _hash(n: int) -> str:
    return "0x" + f"{n:064x}"


def test_as_of_block_waits_for_projection(client: TestClient, db: Session) -> None:
    db.add(_event(5, 0))
    db.add(_event(7, 2))
    db.add(
        IndexerState(
            chain_id=31337,
            last_ingested_block=9,
            last_ingested_hash=_hash(9),
            start_block_hash=_hash(1),
            projected_block=5,
            projected_log_index=0,
        )
    )
    db.commit()
    # Block 7 is ingested but not projected yet: read models are only current up to block 5.
    body = client.get("/indexer/status").json()
    assert (body["as_of_block"], body["as_of_block_hash"], body["sync_status"]) == (
        5,
        "0x" + "00" * 32,
        "projecting",
    )
    assert body["deployment_id"] == f"31337:{_hash(1)}"

    state = db.get(IndexerState, 31337)
    assert state is not None
    state.projected_block, state.projected_log_index = 7, 2
    db.commit()
    body = client.get("/indexer/status").json()
    assert (body["as_of_block"], body["as_of_block_hash"], body["sync_status"]) == (9, _hash(9), "synced")


def test_every_read_says_which_chain_state_it_reflects(client: TestClient, db: Session) -> None:
    """Lets the web tell "not mined" from "mined, not indexed yet", and notice a chain reset."""
    response = client.get("/crops")
    assert response.headers["X-Citrus-Sync-Status"] == "empty"
    assert "X-Citrus-As-Of-Block" not in response.headers
    assert "X-Citrus-Deployment" not in response.headers

    db.add(_event(3, 0))
    db.add(
        IndexerState(
            chain_id=31337,
            last_ingested_block=4,
            last_ingested_hash=_hash(4),
            start_block_hash=_hash(1),
            projected_block=3,
            projected_log_index=0,
        )
    )
    db.commit()
    headers = client.get("/crops").headers
    assert headers["X-Citrus-As-Of-Block"] == "4"
    assert headers["X-Citrus-As-Of-Block-Hash"] == _hash(4)
    assert headers["X-Citrus-Sync-Status"] == "synced"
    assert headers["X-Citrus-Deployment"] == f"31337:{_hash(1)}"
    # Readable from the browser on a cross-origin setup too.
    exposed = client.get("/crops", headers={"Origin": "http://localhost:5173"}).headers
    assert "X-Citrus-Deployment" in exposed.get("access-control-expose-headers", "")


def test_nothing_projected_yet(client: TestClient, db: Session) -> None:
    db.add(_event(3, 0))
    db.add(IndexerState(chain_id=31337, last_ingested_block=4, last_ingested_hash=_hash(4)))
    db.commit()
    headers = client.get("/crops").headers
    assert headers["X-Citrus-Sync-Status"] == "projecting"
    assert "X-Citrus-As-Of-Block" not in headers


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
