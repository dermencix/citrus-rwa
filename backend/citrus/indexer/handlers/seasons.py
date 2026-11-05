from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from citrus.db.models import (
    ChainEvent,
    Claimable,
    HarvestReport,
    ProducerAgreement,
    Season,
    SeasonDayCapacity,
    TreeOwnership,
    TreeSeason,
)
from citrus.indexer.handlers import get_or_create, on
from citrus.indexer.handlers.harvest import require_lot

C = "CitrusSeasonManager"

# Order matches the Solidity enums.
SEASON_STATES = ["None", "Open", "Snapshotting", "Locked", "Harvesting", "Finalized"]
AGREEMENT_KINDS = ["None", "HarvestShare", "FixedFee", "Hybrid"]


def _season(s: Session, e: ChainEvent) -> Season:
    season = s.get(Season, int(e.args["seasonId"]))
    if season is None:
        raise LookupError(f"season {e.args['seasonId']} not projected yet")
    return season


def _tree_season(s: Session, season_id: int, tree_id: int) -> TreeSeason:
    ts = s.get(TreeSeason, {"season_id": season_id, "tree_id": tree_id})
    if ts is None:
        raise LookupError(f"tree {tree_id} not in season {season_id}")
    return ts


def _report(s: Session, e: ChainEvent) -> HarvestReport:
    report = s.get(HarvestReport, int(e.args["reportId"]))
    if report is None:
        raise LookupError(f"report {e.args['reportId']} not projected yet")
    return report


@on(C, "SeasonOpened")
def season_opened(s: Session, e: ChainEvent) -> None:
    cfg = e.args["config"]
    season_id = int(e.args["seasonId"])
    s.add(
        Season(
            season_id=season_id,
            crop_id=int(cfg["cropId"]),
            marketing_year=int(cfg["marketingYear"]),
            location_id=int(cfg["locationId"]),
            producer=cfg["producer"],
            window_start_day=int(cfg["windowStartDay"]),
            window_end_day=int(cfg["windowEndDay"]),
            plan_deadline_day=int(cfg["planDeadlineDay"]),
            daily_capacity=int(cfg["dailyCapacity"]),
            shelf_life_days=int(cfg["shelfLifeDays"]),
            storage_class=int(cfg["storageClass"]),
            state="Open",
            tree_count=0,
            snapshotted=0,
            planned=0,
            approved=0,
        )
    )
    agreement = cfg["agreement"]
    s.add(
        ProducerAgreement(
            season_id=season_id,
            kind=AGREEMENT_KINDS[int(agreement["kind"])],
            beneficiary_share_bps=int(agreement["beneficiaryShareBps"]),
            fixed_fee_wei=Decimal(agreement["fixedFeeWei"]),
        )
    )


@on(C, "SeasonStateChanged")
def state_changed(s: Session, e: ChainEvent) -> None:
    season = _season(s, e)
    season.state = SEASON_STATES[int(e.args["state"])]
    if season.state == "Snapshotting":
        # The contract fixes treeCount from treeCountByCrop at this moment; trees cannot be burned.
        season.tree_count = (
            s.scalar(
                select(func.count()).select_from(TreeOwnership).where(TreeOwnership.crop_id == season.crop_id)
            )
            or 0
        )


@on(C, "BeneficiaryRecorded")
def beneficiary_recorded(s: Session, e: ChainEvent) -> None:
    s.add(
        TreeSeason(
            season_id=int(e.args["seasonId"]),
            tree_id=int(e.args["treeId"]),
            beneficiary=e.args["beneficiary"],
            planned=False,
        )
    )
    _season(s, e).snapshotted += 1


def _plan(s: Session, e: ChainEvent) -> None:
    """Mirrors CitrusSeasonManager._plan."""
    season = _season(s, e)
    ts = _tree_season(s, season.season_id, int(e.args["treeId"]))
    day = int(e.args["day"])
    if ts.planned:
        if ts.harvest_day == day:
            return
        get_or_create(
            s, SeasonDayCapacity, {"planned": 0}, season_id=season.season_id, day=ts.harvest_day
        ).planned -= 1
    else:
        ts.planned = True
        season.planned += 1
    get_or_create(s, SeasonDayCapacity, {"planned": 0}, season_id=season.season_id, day=day).planned += 1
    ts.harvest_day = day


on(C, "HarvestDayChosen")(_plan)
on(C, "HarvestDaySetByProducer")(_plan)


@on(C, "ReportSubmitted")
def report_submitted(s: Session, e: ChainEvent) -> None:
    report_id = int(e.args["reportId"])
    s.add(
        HarvestReport(
            report_id=report_id,
            season_id=int(e.args["seasonId"]),
            tree_id=int(e.args["treeId"]),
            grams=int(e.args["grams"]),
            grade=int(e.args["grade"]),
            report_hash=e.args["reportHash"],
            submitter=e.tx_from,
            status="Pending",
        )
    )
    _tree_season(s, int(e.args["seasonId"]), int(e.args["treeId"])).latest_report_id = report_id


@on(C, "ReportApproved")
def report_approved(s: Session, e: ChainEvent) -> None:
    report = _report(s, e)
    report.status = "Approved"
    report.auditor = e.args["auditor"]
    season = s.get(Season, report.season_id)
    assert season is not None
    season.approved += 1

    lot_id = int(e.args["lotId"])
    if lot_id == 0:  # zero-gram harvest
        return
    beneficiary_grams = int(e.args["beneficiaryGrams"])
    producer_grams = int(e.args["producerGrams"])
    report.lot_id = lot_id
    report.beneficiary_grams = beneficiary_grams
    report.producer_grams = producer_grams

    beneficiary = _tree_season(s, report.season_id, report.tree_id).beneficiary
    for account, grams in ((beneficiary, beneficiary_grams), (season.producer, producer_grams)):
        get_or_create(
            s, Claimable, {"claimable": 0, "claimed": 0}, lot_id=lot_id, account=account
        ).claimable += grams
    require_lot(s, lot_id).approved_grams += report.grams


@on(C, "ReportRejected")
def report_rejected(s: Session, e: ChainEvent) -> None:
    report = _report(s, e)
    report.status = "Rejected"
    report.auditor = e.args["auditor"]
    report.reject_reason_hash = e.args["reasonHash"]


@on(C, "Claimed")
def claimed(s: Session, e: ChainEvent) -> None:
    lot_id = int(e.args["lotId"])
    grams = int(e.args["grams"])
    row = get_or_create(
        s, Claimable, {"claimable": 0, "claimed": 0}, lot_id=lot_id, account=e.args["account"]
    )
    row.claimable -= grams
    row.claimed += grams
    require_lot(s, lot_id).claimed_grams += grams
