"""Service fee handlers (M11.2, ADR-0013): a tree-season's fee from the agreement at the snapshot,
the payment (payer, block, allowance) and the share forfeited on approval."""

from collections.abc import Mapping
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, HarvestReport, SimAllowance, TreeSeason
from citrus.indexer.handlers.seasons import (
    beneficiary_recorded,
    report_submitted,
    season_opened,
    service_fee_paid,
    share_forfeited,
)
from citrus.indexer.handlers.sim import UNLIMITED, approval

SEASONS = "0x" + "5a" * 20
PRODUCER = "0x" + "70" * 20
AYSE = "0x" + "aa" * 20
BUYER = "0x" + "bb" * 20
FEE = 100 * 10**18
KINDS = {"HarvestShare": 1, "FixedFee": 2, "Hybrid": 3}


def _ev(
    name: str, args: Mapping[str, object], log_index: int = 0, contract: str = "CitrusSeasonManager"
) -> ChainEvent:
    return ChainEvent(
        contract=contract,
        event_name=name,
        args=dict(args),
        address=SEASONS if contract == "CitrusSeasonManager" else "0x" + "51" * 20,
        block_number=7,
        log_index=log_index,
        tx_hash="0x" + "ff" * 32,
    )


def _open(db: Session, kind: str, bps: int, fee: int, season_id: int = 1) -> None:
    config = {
        "cropId": "1",
        "marketingYear": "2026",
        "locationId": "7",
        "producer": PRODUCER,
        "windowStartDay": "90",
        "windowEndDay": "120",
        "planDeadlineDay": "80",
        "dailyCapacity": "2",
        "shelfLifeDays": "30",
        "storageClass": "1",
        "agreement": {"kind": str(KINDS[kind]), "beneficiaryShareBps": str(bps), "fixedFeeWei": str(fee)},
    }
    season_opened(
        db,
        _ev(
            "SeasonOpened",
            {"seasonId": str(season_id), "cropId": "1", "marketingYear": "2026", "config": config},
        ),
    )
    db.flush()


def _record(db: Session, tree_id: int, beneficiary: str, season_id: int = 1) -> TreeSeason:
    beneficiary_recorded(
        db,
        _ev(
            "BeneficiaryRecorded",
            {"seasonId": str(season_id), "treeId": str(tree_id), "beneficiary": beneficiary},
        ),
    )
    db.flush()
    ts = db.get(TreeSeason, (season_id, tree_id))
    assert ts is not None
    return ts


@pytest.mark.parametrize(
    ("kind", "bps", "fee", "owed"),
    [("HarvestShare", 7_000, 0, 0), ("FixedFee", 10_000, FEE, FEE), ("Hybrid", 7_000, FEE, FEE)],
)
def test_snapshot_records_the_fee_each_tree_owes(
    db: Session, kind: str, bps: int, fee: int, owed: int
) -> None:
    _open(db, kind, bps, fee)
    assert int(_record(db, 1, AYSE).fee_wei) == owed
    # The producer's own tree owes nothing (CitrusSeasonManager._feeDue).
    assert int(_record(db, 2, PRODUCER).fee_wei) == 0


def _approve_sim(db: Session, owner: str, value: int) -> None:
    approval(
        db, _ev("Approval", {"owner": owner, "spender": SEASONS, "value": str(value)}, contract="MockSIM")
    )
    db.flush()


def _pay(db: Session, tree_id: int, payer: str, log_index: int = 1) -> None:
    args = {"seasonId": "1", "treeId": str(tree_id), "payer": payer, "producer": PRODUCER, "amount": str(FEE)}
    service_fee_paid(db, _ev("ServiceFeePaid", args, log_index))
    db.flush()


def test_payment_records_the_payer_and_spends_a_limited_allowance(db: Session) -> None:
    _open(db, "Hybrid", 7_000, FEE)
    _record(db, 1, AYSE)
    ts = _record(db, 2, AYSE)
    _approve_sim(db, AYSE, 2 * FEE)
    _pay(db, 1, AYSE, 1)
    _pay(db, 2, AYSE, 2)  # one transferFrom in the contract, one event per tree here
    assert (ts.fee_payer, ts.fee_paid_block) == (AYSE, 7)
    row = db.get(SimAllowance, (AYSE, SEASONS))
    assert row is not None and int(row.amount) == 0


def test_payment_keeps_an_unlimited_allowance_and_needs_one(db: Session) -> None:
    _open(db, "FixedFee", 10_000, FEE)
    _record(db, 1, AYSE)
    _record(db, 2, AYSE)
    _approve_sim(db, BUYER, UNLIMITED)
    _pay(db, 1, BUYER)  # anyone may pay
    row = db.get(SimAllowance, (BUYER, SEASONS))
    assert row is not None and int(row.amount) == UNLIMITED
    with pytest.raises(LookupError):
        _pay(db, 2, AYSE)  # no allowance projected: the contract's transferFrom would have reverted


@pytest.mark.parametrize("grams", [51_429, 0])
def test_forfeit_marks_the_report_and_the_tree_season(db: Session, grams: int) -> None:
    _open(db, "Hybrid", 7_000, FEE)
    ts = _record(db, 1, AYSE)
    args = {
        "reportId": "1",
        "seasonId": "1",
        "treeId": "1",
        "grams": "73471",
        "grade": "1",
        "reportHash": "0x" + "01" * 32,
        "submitter": PRODUCER,
    }
    report_submitted(db, _ev("ReportSubmitted", args))
    db.flush()
    forfeit = {"reportId": "1", "seasonId": "1", "treeId": "1", "beneficiary": AYSE, "grams": str(grams)}
    share_forfeited(db, _ev("ShareForfeited", forfeit, 2))
    db.flush()
    report = db.get(HarvestReport, 1)
    assert report is not None and report.forfeited_grams == grams
    assert ts.forfeited_grams == grams
    assert ts.fee_wei == Decimal(FEE) and ts.fee_payer is None
