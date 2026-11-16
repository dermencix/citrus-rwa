from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, IdPath, today
from citrus.api.paging import PageDep
from citrus.api.views import lot_out
from citrus.db.models import HarvestReport, Lot, LotBalance

router = APIRouter(prefix="/lots", tags=["lots"])


@router.get("")
def list_lots(db: Db, page: PageDep) -> list[schemas.LotOut]:
    day = today(db)
    query = select(Lot)
    if (after := page.after_id()) is not None:
        query = query.where(Lot.lot_id > after)
    rows = db.scalars(query.order_by(Lot.lot_id).limit(page.fetch)).all()
    lots = page.take(rows, lambda lot: str(lot.lot_id))
    return [lot_out(lot, day) for lot in lots]


@router.get("/{lot_id}")
def get_lot(lot_id: IdPath, db: Db) -> schemas.LotDetailOut:
    lot = db.get(Lot, lot_id)
    if lot is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lot not found")
    reports = db.scalars(
        select(HarvestReport)
        .where(HarvestReport.lot_id == lot_id, HarvestReport.status == "Approved")
        .order_by(HarvestReport.report_id)
    )
    holders = db.scalars(
        select(LotBalance)
        .where(LotBalance.lot_id == lot_id, LotBalance.balance > 0)
        .order_by(LotBalance.account)
    )
    return schemas.LotDetailOut(
        **lot_out(lot, today(db)).model_dump(),
        provenance=[
            schemas.ProvenanceOut(
                report_id=r.report_id, season_id=r.season_id, tree_id=r.tree_id, grams=r.grams
            )
            for r in reports
        ],
        holders=[schemas.HolderOut(account=h.account, balance=h.balance) for h in holders],
    )
