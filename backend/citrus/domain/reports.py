"""Money supply and stock reports (M4 definition of done: both must be internally consistent).

Money: SIM only enters through reasoned mints and never leaves, so
    total minted == sum of all balances.
Stock, per lot:
    approved = claimed + still claimable + lost (claimable when the lot expired)
    claimed  = circulating + consumed by the Hal + wasted (other burns)
"""

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from citrus.db.models import Actor, Claimable, Lot, SimBalance, SimClockState, SimSupplyEvent, TreeSeason
from citrus.domain.lots import lot_status


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class MoneySupply:
    total_minted: int
    total_held: int
    minted_by_reason: dict[str, int]
    held_by_group: dict[str, int]
    checks: list[Check]
    service_fees_paid: int = 0  # SIM that changed hands as producer service fees (M11; not a mint)


@dataclass
class StockRow:
    approved: int = 0
    claimed: int = 0
    claimable: int = 0
    lost: int = 0
    circulating: int = 0
    consumed: int = 0
    wasted: int = 0

    def add(self, other: StockRow) -> None:
        for name in self.__dataclass_fields__:
            setattr(self, name, getattr(self, name) + getattr(other, name))


@dataclass
class StockReport:
    total: StockRow
    by_crop: dict[int, StockRow]
    by_lot: dict[int, StockRow]
    checks: list[Check] = field(default_factory=list)


def _group_for(address: str, actor_keys: dict[str, str], hal_address: str | None) -> str:
    if hal_address and address == hal_address:
        return "hal"
    key = actor_keys.get(address)
    if key in ("treasury", "producer", "admin"):
        return key
    return "participants" if key else "other"


def money_supply(s: Session, hal_address: str | None) -> MoneySupply:
    minted_by_reason: dict[str, int] = defaultdict(int)
    for reason, amount in s.execute(
        select(SimSupplyEvent.reason, func.sum(SimSupplyEvent.amount)).group_by(SimSupplyEvent.reason)
    ):
        minted_by_reason[reason] = int(amount)
    actor_keys = {a.address: a.key for a in s.scalars(select(Actor))}
    held_by_group: dict[str, int] = defaultdict(int)
    for row in s.scalars(select(SimBalance).where(SimBalance.balance > 0)):
        held_by_group[_group_for(row.account, actor_keys, hal_address)] += int(row.balance)

    total_minted = sum(minted_by_reason.values())
    total_held = sum(held_by_group.values())
    fees = s.scalar(select(func.sum(TreeSeason.fee_wei)).where(TreeSeason.fee_payer.is_not(None)))
    return MoneySupply(
        service_fees_paid=int(fees or 0),
        total_minted=total_minted,
        total_held=total_held,
        minted_by_reason=dict(minted_by_reason),
        held_by_group=dict(held_by_group),
        checks=[
            Check(
                "SIM yalnızca mint ile oluşur",
                total_minted == total_held,
                f"mint {total_minted} = bakiyeler {total_held}",
            )
        ],
    )


def stock(s: Session) -> StockReport:
    clock = s.get(SimClockState, 1)
    today = clock.today if clock else 0
    outstanding = {
        lot_id: int(total or 0)
        for lot_id, total in s.execute(
            select(Claimable.lot_id, func.sum(Claimable.claimable)).group_by(Claimable.lot_id)
        )
    }
    report = StockReport(total=StockRow(), by_crop=defaultdict(StockRow), by_lot={})
    approved_failures: list[Check] = []
    claimed_failures: list[Check] = []
    for lot in s.scalars(select(Lot).order_by(Lot.lot_id)):
        open_claims = outstanding.get(lot.lot_id, 0)
        expired = lot_status(today, lot.expiry_day, lot.total_supply) != "Active"
        row = StockRow(
            approved=lot.approved_grams,
            claimed=lot.claimed_grams,
            claimable=0 if expired else open_claims,
            lost=open_claims if expired else 0,
            circulating=lot.total_supply,
            consumed=lot.consumed_grams,
            wasted=lot.burned_grams - lot.consumed_grams,
        )
        report.by_lot[lot.lot_id] = row
        report.by_crop[lot.crop_id].add(row)
        report.total.add(row)

        if row.approved != row.claimed + row.claimable + row.lost:
            approved_failures.append(Check(f"parti {lot.lot_id}", False, _detail_approved(row)))
        if row.claimed != row.circulating + row.consumed + row.wasted or row.wasted < 0:
            claimed_failures.append(Check(f"parti {lot.lot_id}", False, _detail_claimed(row)))

    # Totals can balance while two lots err in opposite directions, so per-lot failures also fail.
    t = report.total
    report.checks = [
        Check(
            "Onaylanan = claim edilen + talep edilebilir + kaybolan",
            t.approved == t.claimed + t.claimable + t.lost and not approved_failures,
            _detail_approved(t),
        ),
        Check(
            "Claim edilen = dolaşımda + tüketilen + imha edilen",
            t.claimed == t.circulating + t.consumed + t.wasted and not claimed_failures,
            _detail_claimed(t),
        ),
        *approved_failures,
        *claimed_failures,
    ]
    report.by_crop = dict(report.by_crop)
    return report


def _detail_approved(r: StockRow) -> str:
    return f"{r.approved} = {r.claimed} + {r.claimable} + {r.lost}"


def _detail_claimed(r: StockRow) -> str:
    return f"{r.claimed} = {r.circulating} + {r.consumed} + {r.wasted}"
