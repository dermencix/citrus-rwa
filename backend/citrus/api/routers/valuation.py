"""Tree valuation next to the market price (design doc §11.3, ADR-0008).

Read-only. `citrus simulate` stored each tree's expected cash flows from a basis (the value per kg
of the crop's next season, as of day 0 and of each season opening). The API takes the latest basis
on or before today, keeps only the seasons a buyer today would still get (no snapshot yet, cash day
not passed) and discounts them from today. It never looks at a basis dated after today.
"""

import math
from collections import defaultdict

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, IdPath, today
from citrus.api.views import wei
from citrus.db.models import Listing, Season, Trade, TreeValuation, ValuationBasis
from citrus.plan import valuation

router = APIRouter(tags=["valuation"])

LABEL = "decision_support"
OPEN = "Open"  # before the snapshot starts, the season's right still follows the NFT


def _rates(rate: float) -> list[float]:
    return sorted({*valuation.RATES, rate})


class _View:
    """One request's snapshot: latest bases, season rights, tree market prices."""

    def __init__(self, db: Db):
        self.db = db
        self.today = today(db)
        self.bases: dict[int, ValuationBasis] = {}
        known = select(ValuationBasis).where(ValuationBasis.as_of_day <= self.today)
        for b in db.scalars(known.order_by(ValuationBasis.as_of_day)):
            self.bases[b.crop_id] = b
        self.fixed: set[tuple[int, int]] = {
            (s.crop_id, s.marketing_year) for s in db.scalars(select(Season)) if s.state != OPEN
        }
        self.listing: dict[int, int] = {}
        for listing in db.scalars(select(Listing).where(Listing.asset_type == "Tree", Listing.active)):
            price = int(listing.price_per_unit)
            self.listing[listing.token_id] = min(price, self.listing.get(listing.token_id, price))
        tree_listing = {
            listing.listing_id: listing.token_id
            for listing in db.scalars(select(Listing).where(Listing.asset_type == "Tree"))
        }
        self.trade: dict[int, int] = {}
        for t in db.scalars(select(Trade).order_by(Trade.block_number, Trade.log_index)):
            if t.listing_id in tree_listing:
                self.trade[tree_listing[t.listing_id]] = int(t.total_price)

    def included(self, crop_id: int, f: valuation.Flow) -> bool:
        return (crop_id, f.marketing_year) not in self.fixed and f.day >= self.today

    def tree(self, row: TreeValuation, basis: ValuationBasis) -> schemas.TreeValueOut:
        flows = [f for f in valuation.flows_of(row.flows) if self.included(row.crop_id, f)]
        rate = float(basis.discount_rate)
        return schemas.TreeValueOut(
            tree_id=row.tree_id,
            crop_id=row.crop_id,
            basis_day=basis.as_of_day,
            value=wei(valuation.present_value(flows, self.today, rate)),
            values=[
                schemas.RateValueOut(rate=r, value=wei(valuation.present_value(flows, self.today, r)))
                for r in _rates(rate)
            ],
            first_year=flows[0].marketing_year if flows else None,
            seasons=len(flows),
            listing_price=wei(self.listing[row.tree_id]) if row.tree_id in self.listing else None,
            last_trade_price=wei(self.trade[row.tree_id]) if row.tree_id in self.trade else None,
        )


def _basis_out(b: ValuationBasis) -> schemas.ValuationBasisOut:
    return schemas.ValuationBasisOut(
        crop_id=b.crop_id,
        as_of_day=b.as_of_day,
        as_of_date=b.as_of_date,
        marketing_year=b.marketing_year,
        model_version=b.model_version,
        input_hash=b.input_hash,
        scenarios=b.scenarios,
        price_years=list(b.price_years),
        value_per_kg=float(b.value_per_kg),
        tail_per_kg=float(b.tail_per_kg),
    )


@router.get("/valuation/trees")
def tree_values(db: Db) -> schemas.TreeValuesOut:
    view = _View(db)
    out = schemas.TreeValuesOut(enabled=False, label=LABEL, today=view.today)
    if not view.bases:
        out.reason = "off"
        return out
    any_basis = next(iter(view.bases.values()))
    out.enabled = True
    out.discount_rate = float(any_basis.discount_rate)
    out.max_age = any_basis.max_age
    out.rates = _rates(out.discount_rate)
    out.bases = [_basis_out(b) for _, b in sorted(view.bases.items())]
    rows: dict[int, list[TreeValuation]] = defaultdict(list)
    for row in db.scalars(
        select(TreeValuation)
        .where(TreeValuation.as_of_day.in_({b.as_of_day for b in view.bases.values()}))
        .order_by(TreeValuation.tree_id)
    ):
        rows[row.crop_id].append(row)
    out.trees = sorted(
        (
            view.tree(row, basis)
            for crop_id, basis in view.bases.items()
            for row in rows[crop_id]
            if row.as_of_day == basis.as_of_day
        ),
        key=lambda t: t.tree_id,
    )
    return out


@router.get("/valuation/trees/{tree_id}")
def tree_value(tree_id: IdPath, db: Db) -> schemas.TreeValueDetailOut:
    view = _View(db)
    out = schemas.TreeValueDetailOut(enabled=False, label=LABEL, today=view.today)
    row = next(
        iter(
            db.scalars(
                select(TreeValuation)
                .where(TreeValuation.tree_id == tree_id, TreeValuation.as_of_day <= view.today)
                .order_by(TreeValuation.as_of_day.desc())
                .limit(1)
            )
        ),
        None,
    )
    if row is None:
        if not view.bases:
            out.reason = "off"
            return out
        raise HTTPException(404, "no valuation for this tree")
    basis = view.bases.get(row.crop_id)
    if basis is None or basis.as_of_day != row.as_of_day:
        raise HTTPException(404, "no valuation for this tree")
    rate = float(basis.discount_rate)
    out.enabled = True
    out.discount_rate, out.max_age = rate, basis.max_age
    out.basis = _basis_out(basis)
    out.tree = view.tree(row, basis)
    for f in valuation.flows_of(row.flows):
        d = valuation.discount(f.day, view.today, rate)
        out.flows.append(
            schemas.ValueFlowOut(
                marketing_year=f.marketing_year,
                day=f.day,
                grams=f.grams,
                net=wei(f.net_wei),
                fee=wei(f.fee_wei),
                fee_day=f.fee_day,
                discount=d,
                present=wei(math.floor(f.present(view.today, rate))),
                included=view.included(row.crop_id, f),
            )
        )
    return out
