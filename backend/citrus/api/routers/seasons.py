import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from web3 import Web3

from citrus.api import schemas
from citrus.api.deps import Db, require_role
from citrus.api.views import season_label, tree_season_out, wei
from citrus.db.models import (
    HarvestReport,
    ProducerAgreement,
    ReportEvidence,
    Season,
    SeasonDayCapacity,
    TreeSeason,
)

router = APIRouter(tags=["seasons"])


def _season_out(db: Db, season: Season) -> schemas.SeasonOut:
    agreement = db.get(ProducerAgreement, season.season_id)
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
            kind=agreement.kind,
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
def list_seasons(db: Db) -> list[schemas.SeasonOut]:
    return [_season_out(db, s) for s in db.scalars(select(Season).order_by(Season.season_id))]


@router.get("/seasons/{season_id}")
def get_season(season_id: int, db: Db) -> schemas.SeasonOut:
    return _season_out(db, _get_season(db, season_id))


@router.get("/seasons/{season_id}/trees")
def season_trees(season_id: int, db: Db) -> list[schemas.TreeSeasonOut]:
    _get_season(db, season_id)
    rows = db.scalars(
        select(TreeSeason).where(TreeSeason.season_id == season_id).order_by(TreeSeason.tree_id)
    )
    return [tree_season_out(ts) for ts in rows]


@router.get("/seasons/{season_id}/capacity")
def season_capacity(season_id: int, db: Db) -> list[schemas.CapacityDayOut]:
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


def _report_out(db: Db, r: HarvestReport) -> schemas.ReportOut:
    evidence = db.get(ReportEvidence, r.report_hash)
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
        reject_reason_hash=r.reject_reason_hash,
        evidence=evidence.payload if evidence else None,
    )


@router.get("/reports")
def list_reports(
    db: Db,
    season: int | None = None,
    report_status: Annotated[Literal["Pending", "Approved", "Rejected"] | None, Query(alias="status")] = None,
) -> list[schemas.ReportOut]:
    query = select(HarvestReport).order_by(HarvestReport.report_id)
    if season is not None:
        query = query.where(HarvestReport.season_id == season)
    if report_status is not None:
        query = query.where(HarvestReport.status == report_status)
    return [_report_out(db, r) for r in db.scalars(query)]


@router.get("/reports/{report_id}")
def get_report(report_id: int, db: Db) -> schemas.ReportOut:
    report = db.get(HarvestReport, report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "report not found")
    return _report_out(db, report)


def evidence_hash(payload: dict) -> str:
    """keccak256 of canonical JSON; the producer passes this as `reportHash` to submitReport."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "0x" + Web3.keccak(text=canonical).hex().removeprefix("0x")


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
