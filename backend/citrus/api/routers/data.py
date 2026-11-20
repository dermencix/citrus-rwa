"""Real data (M5): source coverage and quality, and the price feed the Hal follows. Read-only."""

from dataclasses import asdict

from fastapi import APIRouter
from sqlalchemy import func, select

from citrus.api import schemas
from citrus.api.deps import Db, today
from citrus.api.views import wei
from citrus.data.check import coverage
from citrus.data.sources import ecb, openmeteo, usda_psd
from citrus.db.models import DataIssue, FeedEvidence, OracleConfig, PriceFeedLatest, PriceFeedReport

router = APIRouter(tags=["data"])

ATTRIBUTIONS = [
    "Hal fiyatları: T.C. Ticaret Bakanlığı Hal Kayıt Sistemi, fiyat istatistikleri (hal.gov.tr)",
    "Antalya Toptancı Hali: Antalya Büyükşehir Belediyesi günlük fiyat bülteni",
    f"Hava: {openmeteo.ATTRIBUTION}",
    "TÜFE: TÜİK, TCMB üzerinden (aylık % değişimlerden zincirlenmiş endeks)",
    ecb.ATTRIBUTION,
    usda_psd.ATTRIBUTION,
]


@router.get("/data/sources")
def data_sources(db: Db) -> schemas.DataSourcesOut:
    issues = db.execute(
        select(DataIssue.source, DataIssue.rule, DataIssue.severity, func.count())
        .group_by(DataIssue.source, DataIssue.rule, DataIssue.severity)
        .order_by(DataIssue.source, func.count().desc())
    )
    return schemas.DataSourcesOut(
        sources=[schemas.DataSourceOut(**asdict(c)) for c in coverage(db)],
        issues=[
            schemas.DataIssueCountOut(source=src, rule=rule, severity=sev, count=n)
            for src, rule, sev, n in issues
        ],
        attributions=ATTRIBUTIONS,
    )


@router.get("/feed/latest")
def feed_latest(db: Db, recent: int = 30) -> schemas.FeedOut:
    day = today(db)
    cfg = db.get(OracleConfig, 1)
    heartbeat = cfg.heartbeat_days if cfg else None
    latest = list(
        db.scalars(select(PriceFeedLatest).order_by(PriceFeedLatest.crop_id, PriceFeedLatest.grade))
    )
    evidence = {
        e.source_hash: e.payload
        for e in db.scalars(
            select(FeedEvidence).where(FeedEvidence.source_hash.in_([x.source_hash for x in latest]))
        )
    }
    reports = db.scalars(
        select(PriceFeedReport)
        .order_by(PriceFeedReport.block_number.desc(), PriceFeedReport.log_index.desc())
        .limit(min(max(recent, 1), 200))
    )
    return schemas.FeedOut(
        today=day,
        hal_feed=cfg.hal_feed if cfg else None,
        heartbeat_days=heartbeat,
        max_deviation_bps=cfg.max_deviation_bps if cfg else None,
        latest=[
            schemas.FeedLatestOut(
                crop_id=x.crop_id,
                grade=x.grade,
                day=x.day,
                price_per_gram=wei(x.price_per_gram),
                source_hash=x.source_hash,
                fresh=heartbeat is not None and day - x.day <= heartbeat,
                evidence_kind=evidence.get(x.source_hash, {}).get("kind"),
                evidence_week=evidence.get(x.source_hash, {}).get("week"),
                admin_override=x.admin_override,
            )
            for x in latest
        ],
        recent=[
            schemas.FeedReportOut(
                block_number=r.block_number,
                crop_id=r.crop_id,
                grade=r.grade,
                day=r.day,
                price_per_gram=wei(r.price_per_gram),
                source_hash=r.source_hash,
                signer=r.signer,
                admin_override=r.admin_override,
            )
            for r in reports
        ],
    )
