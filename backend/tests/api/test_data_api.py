"""/data/sources and /feed/latest (read-only views of M5's real data and price feed)."""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import (
    DataFile,
    DataIssue,
    FeedEvidence,
    MarketPrice,
    OracleConfig,
    PriceFeedLatest,
    PriceFeedReport,
    SimClockState,
)

H1 = "0x" + "11" * 32
H2 = "0x" + "22" * 32
FEEDER = "0xbda5747bfd65f08deb54cb465eb87d40e51b197e"


def test_data_sources_reports_coverage_issues_and_attribution(client: TestClient, db: Session) -> None:
    for i, day in enumerate((date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 10))):
        db.add(
            MarketPrice(
                source="halgov",
                trade_date=day,
                product="NAR",
                variety="NAR",
                kind="conventional",
                unit="Kg",
                avg_price=Decimal(2),
                volume=Decimal(10),
                raw_file=f"f{i}",
            )
        )
        db.add(DataFile(source="halgov", name=f"f{i}", sha256="x", rows=1, status="ingested"))
    db.add(DataIssue(source="halgov", day=date(2024, 1, 2), rule="zero_volume", severity="info", detail={}))
    db.commit()
    body = client.get("/data/sources").json()
    hal = next(s for s in body["sources"] if s["source"] == "halgov")
    assert (hal["rows"], hal["first_day"], hal["last_day"], hal["longest_gap_days"]) == (
        3,
        "2024-01-02",
        "2024-01-10",
        6,
    )
    assert hal["issues"] == {"info": 1}
    assert body["issues"] == [{"source": "halgov", "rule": "zero_volume", "severity": "info", "count": 1}]
    assert any("Open-Meteo" in a for a in body["attributions"])


def test_feed_latest_shows_freshness_and_evidence(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=30))
    db.add(OracleConfig(id=1, hal_feed="0x" + "ab" * 20, heartbeat_days=14, max_deviation_bps=3000))
    db.add(PriceFeedLatest(crop_id=1, grade=1, price_per_gram=Decimal(25 * 10**15), day=20, source_hash=H1))
    db.add(
        PriceFeedLatest(
            crop_id=1,
            grade=2,
            price_per_gram=Decimal(20 * 10**15),
            day=10,
            source_hash=H2,
            admin_override=True,
        )
    )
    db.add(FeedEvidence(source_hash=H1, payload={"kind": "halgov", "week": "2024-01-01"}))
    for block, (grade, admin) in enumerate(((1, False), (2, True)), start=7):
        db.add(
            PriceFeedReport(
                block_number=block,
                log_index=0,
                crop_id=1,
                grade=grade,
                day=20,
                price_per_gram=Decimal(1),
                source_hash=H1,
                signer=FEEDER,
                admin_override=admin,
            )
        )
    db.commit()
    body = client.get("/feed/latest").json()
    assert (body["today"], body["heartbeat_days"], body["max_deviation_bps"]) == (30, 14, 3000)
    a, b = body["latest"]
    assert (a["fresh"], a["evidence_kind"], a["evidence_week"]) == (True, "halgov", "2024-01-01")
    assert (b["fresh"], b["evidence_kind"]) == (False, None)  # 20 days old, heartbeat 14
    assert (a["admin_override"], b["admin_override"]) == (False, True)
    assert [r["block_number"] for r in body["recent"]] == [8, 7]  # newest first
    assert body["recent"][0]["admin_override"] is True
