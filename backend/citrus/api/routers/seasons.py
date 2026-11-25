from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, IdPath, require_role
from citrus.api.paging import UINT256_MAX, PageDep
from citrus.api.views import SeasonState, normalize_address, season_label, tree_season_out, wei
from citrus.db.models import (
    HarvestReport,
    ProducerAgreement,
    ReportEvidence,
    Season,
    SeasonDayCapacity,
    TreeSeason,
)
from citrus.domain.evidence import evidence_hash

router = APIRouter(tags=["seasons"])


def _season_out(season: Season, agreement: ProducerAgreement | None) -> schemas.SeasonOut:
    return schemas.SeasonOut(
        season_id=season.season_id,
        label=season_label(season.marketing_year),
        crop_id=season.crop_id,
        marketing_year=season.marketing_year,
        location_id=season.location_id,
        producer=season.producer,
        window_start_day=season.window_start_day,
        window_end_day=season.window_end_day,
        plan_deadline_day=season.plan_deadline_day,
        daily_capacity=season.daily_capacity,
        shelf_life_days=season.shelf_life_days,
        storage_class=season.storage_class,
        state=season.state,
        tree_count=season.tree_count,
        snapshotted=season.snapshotted,
        planned=season.planned,
        approved=season.approved,
        agreement=schemas.AgreementOut(
            # The contract accepts only these three kinds (None reverts), so the projection holds one.
            kind=cast(schemas.AgreementKind, agreement.kind),
            beneficiary_share_bps=agreement.beneficiary_share_bps,
            fixed_fee_wei=wei(agreement.fixed_fee_wei),
        )
        if agreement
        else None,
    )


def _get_season(db: Db, season_id: int) -> Season:
    season = db.get(Season, season_id)
    if season is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "season not found")
    return season


@router.get("/seasons")
def list_seasons(
    db: Db,
    page: PageDep,
    state: SeasonState | None = None,
    crop: Annotated[int | None, Query(ge=0, le=65_535)] = None,
    marketing_year: Annotated[int | None, Query(ge=0, le=65_535)] = None,
) -> list[schemas.SeasonOut]:
    query = select(Season)
    if state is not None:
        query = query.where(Season.state == state)
    if crop is not None:
        query = query.where(Season.crop_id == crop)
    if marketing_year is not None:
        query = query.where(Season.marketing_year == marketing_year)
    if (after := page.after_id()) is not None:
        query = query.where(Season.season_id > after)
    seasons = page.take(
        db.scalars(query.order_by(Season.season_id).limit(page.fetch)).all(), lambda s: str(s.season_id)
    )
    ids = [s.season_id for s in seasons]
    agreements = {
        a.season_id: a
        for a in db.scalars(select(ProducerAgreement).where(ProducerAgreement.season_id.in_(ids)))
    }
    return [_season_out(s, agreements.get(s.season_id)) for s in seasons]


@router.get("/seasons/{season_id}")
def get_season(season_id: IdPath, db: Db) -> schemas.SeasonOut:
    return _season_out(_get_season(db, season_id), db.get(ProducerAgreement, season_id))


@router.get("/seasons/{season_id}/trees")
def season_trees(season_id: IdPath, db: Db, page: PageDep) -> list[schemas.TreeSeasonOut]:
    _get_season(db, season_id)
    query = select(TreeSeason).where(TreeSeason.season_id == season_id)
    if (after := page.after_id()) is not None:
        query = query.where(TreeSeason.tree_id > after)
    rows = db.scalars(query.order_by(TreeSeason.tree_id).limit(page.fetch)).all()
    return [tree_season_out(ts) for ts in page.take(rows, lambda ts: str(ts.tree_id))]


@router.get("/seasons/{season_id}/capacity")
def season_capacity(season_id: IdPath, db: Db) -> list[schemas.CapacityDayOut]:
    """Every day of the harvest window with how many trees are planned on it."""
    season = _get_season(db, season_id)
    planned = {
        row.day: row.planned
        for row in db.scalars(select(SeasonDayCapacity).where(SeasonDayCapacity.season_id == season_id))
    }
    return [
        schemas.CapacityDayOut(day=day, planned=planned.get(day, 0), capacity=season.daily_capacity)
        for day in range(season.window_start_day, season.window_end_day + 1)
    ]


def _report_out(r: HarvestReport, evidence: ReportEvidence | None) -> schemas.ReportOut:
    return schemas.ReportOut(
        report_id=r.report_id,
        season_id=r.season_id,
        tree_id=r.tree_id,
        grams=r.grams,
        grade=r.grade,
        report_hash=r.report_hash,
        submitter=r.submitter,
        status=r.status,
        auditor=r.auditor,
        lot_id=r.lot_id,
        beneficiary_grams=r.beneficiary_grams,
        producer_grams=r.producer_grams,
        forfeited_grams=r.forfeited_grams,
        reject_reason_hash=r.reject_reason_hash,
        evidence=evidence.payload if evidence else None,
    )


@router.get("/reports")
def list_reports(
    db: Db,
    page: PageDep,
    season: Annotated[int | None, Query(ge=0, le=UINT256_MAX)] = None,
    report_status: Annotated[Literal["Pending", "Approved", "Rejected"] | None, Query(alias="status")] = None,
    producer: str | None = None,
    tree: Annotated[int | None, Query(ge=0, le=UINT256_MAX)] = None,
) -> list[schemas.ReportOut]:
    """`producer` is the season's producer. Ordered by report id."""
    query = select(HarvestReport)
    if producer is not None:
        query = query.where(
            HarvestReport.season_id.in_(
                select(Season.season_id).where(Season.producer == normalize_address(producer))
            )
        )
    if tree is not None:
        query = query.where(HarvestReport.tree_id == tree)
    if season is not None:
        query = query.where(HarvestReport.season_id == season)
    if report_status is not None:
        query = query.where(HarvestReport.status == report_status)
    if (after := page.after_id()) is not None:
        query = query.where(HarvestReport.report_id > after)
    rows = db.scalars(query.order_by(HarvestReport.report_id).limit(page.fetch)).all()
    reports = page.take(rows, lambda r: str(r.report_id))
    hashes = {r.report_hash for r in reports}
    known = select(ReportEvidence).where(ReportEvidence.report_hash.in_(hashes))
    evidence = {e.report_hash: e for e in db.scalars(known)}
    return [_report_out(r, evidence.get(r.report_hash)) for r in reports]


@router.get("/reports/{report_id}")
def get_report(report_id: IdPath, db: Db) -> schemas.ReportOut:
    report = db.get(HarvestReport, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "report not found")
    return _report_out(report, db.get(ReportEvidence, report.report_hash))


@router.post("/report-evidence", status_code=status.HTTP_201_CREATED)
def add_evidence(
    body: schemas.EvidenceIn,
    db: Db,
    producer: Annotated[str, Depends(require_role("PRODUCER_ROLE"))],
) -> schemas.EvidenceOut:
    payload = body.model_dump()
    report_hash = evidence_hash(payload)
    if db.get(ReportEvidence, report_hash) is None:
        db.add(ReportEvidence(report_hash=report_hash, payload=payload, created_by=producer))
    return schemas.EvidenceOut(report_hash=report_hash)
