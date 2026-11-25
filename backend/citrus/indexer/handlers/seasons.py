from decimal import Decimal
from typing import Any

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
from citrus.indexer.handlers import find, get_or_create, on
from citrus.indexer.handlers.harvest import require_lot
from citrus.indexer.handlers.sim import spend_allowance

C = "CitrusSeasonManager"

# Order matches the Solidity enums.
SEASON_STATES = ["None", "Open", "Snapshotting", "Locked", "Harvesting", "Finalized"]
AGREEMENT_KINDS = ["None", "HarvestShare", "FixedFee", "Hybrid"]
FEE_KINDS = ("FixedFee", "Hybrid")  # agreements with a per-tree service fee (ADR-0013)


def _season(s: Session, e: ChainEvent) -> Season:
    season = find(s, Season, int(e.args["seasonId"]))
    if season is None:
        raise LookupError(f"season {e.args['seasonId']} not projected yet")
    return season


def _tree_season(s: Session, season_id: int, tree_id: int) -> TreeSeason:
    ts = find(s, TreeSeason, {"season_id": season_id, "tree_id": tree_id})
    if ts is None:
        raise LookupError(f"tree {tree_id} not in season {season_id}")
    return ts


def _report(s: Session, e: ChainEvent) -> HarvestReport:
    report = find(s, HarvestReport, int(e.args["reportId"]))
    if report is None:
        raise LookupError(f"report {e.args['reportId']} not projected yet")
    return report


def _apply_config(season: Season, agreement: ProducerAgreement, cfg: dict[str, Any]) -> None:
    season.crop_id = int(cfg["cropId"])
    season.marketing_year = int(cfg["marketingYear"])
    season.location_id = int(cfg["locationId"])
    season.producer = cfg["producer"]
    season.window_start_day = int(cfg["windowStartDay"])
    season.window_end_day = int(cfg["windowEndDay"])
    season.plan_deadline_day = int(cfg["planDeadlineDay"])
    season.daily_capacity = int(cfg["dailyCapacity"])
    season.shelf_life_days = int(cfg["shelfLifeDays"])
    season.storage_class = int(cfg["storageClass"])
    terms = cfg["agreement"]
    agreement.kind = AGREEMENT_KINDS[int(terms["kind"])]
    agreement.beneficiary_share_bps = int(terms["beneficiaryShareBps"])
    agreement.fixed_fee_wei = Decimal(terms["fixedFeeWei"])


@on(C, "SeasonOpened")
def season_opened(s: Session, e: ChainEvent) -> None:
    season_id = int(e.args["seasonId"])
    season = Season(season_id=season_id, state="Open", tree_count=0, snapshotted=0, planned=0, approved=0)
    agreement = ProducerAgreement(season_id=season_id)
    _apply_config(season, agreement, e.args["config"])
    s.add_all([season, agreement])


@on(C, "SeasonConfigUpdated")
def season_config_updated(s: Session, e: ChainEvent) -> None:
    """Only while Open (the contract enforces it); crop and marketing year never change."""
    season = _season(s, e)
    agreement = find(s, ProducerAgreement, season.season_id)
    if agreement is None:
        raise LookupError(f"agreement of season {season.season_id} not projected yet")
    _apply_config(season, agreement, e.args["config"])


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


def tree_fee_wei(kind: str, fixed_fee_wei: int, beneficiary: str, producer: str) -> int:
    """What a tree-season owes; mirrors CitrusSeasonManager._feeDue before any payment."""
    if kind not in FEE_KINDS or beneficiary == producer:
        return 0
    return fixed_fee_wei


@on(C, "BeneficiaryRecorded")
def beneficiary_recorded(s: Session, e: ChainEvent) -> None:
    season = _season(s, e)
    agreement = find(s, ProducerAgreement, season.season_id)
    if agreement is None:
        raise LookupError(f"agreement of season {season.season_id} not projected yet")
    beneficiary = e.args["beneficiary"]
    # The agreement changes only while Open, so it is final once the snapshot runs.
    fee = tree_fee_wei(agreement.kind, int(agreement.fixed_fee_wei), beneficiary, season.producer)
    s.add(
        TreeSeason(
            season_id=season.season_id,
            tree_id=int(e.args["treeId"]),
            beneficiary=beneficiary,
            planned=False,
            fee_wei=Decimal(fee),
        )
    )
    season.snapshotted += 1


@on(C, "ServiceFeePaid")
def service_fee_paid(s: Session, e: ChainEvent) -> None:
    """The fee goes straight to the producer (MockSIM.Transfer moves the balances); the manager
    pulled it with transferFrom, which lowers the payer's allowance without an Approval event."""
    ts = _tree_season(s, int(e.args["seasonId"]), int(e.args["treeId"]))
    ts.fee_payer = e.args["payer"]
    ts.fee_paid_block = e.block_number
    spend_allowance(s, e.args["payer"], e.address, int(e.args["amount"]))


@on(C, "ShareForfeited")
def share_forfeited(s: Session, e: ChainEvent) -> None:
    """Emitted after ReportApproved, which already credited the real split (beneficiary 0)."""
    report = _report(s, e)
    grams = int(e.args["grams"])
    report.forfeited_grams = grams
    _tree_season(s, report.season_id, report.tree_id).forfeited_grams = grams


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
            submitter=e.args["submitter"],  # the real msg.sender (a contract wallet may differ from tx_from)
            status="Pending",
        )
    )
    _tree_season(s, int(e.args["seasonId"]), int(e.args["treeId"])).latest_report_id = report_id


@on(C, "ReportApproved")
def report_approved(s: Session, e: ChainEvent) -> None:
    report = _report(s, e)
    report.status = "Approved"
    report.auditor = e.args["auditor"]
    season = find(s, Season, report.season_id)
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
