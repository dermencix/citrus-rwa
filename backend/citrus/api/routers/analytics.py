from collections import defaultdict
from dataclasses import asdict

from fastapi import APIRouter
from sqlalchemy import func, select, tuple_

from citrus.api import schemas
from citrus.api.deps import Db, DeploymentDep, today
from citrus.api.paging import PageDep
from citrus.api.views import normalize_address, wei
from citrus.db.models import HalDailyFill, HalProduct, HalPurchase, PriceObservation
from citrus.domain import reports

router = APIRouter(tags=["analytics"])


def _checks(checks: list[reports.Check]) -> list[schemas.CheckOut]:
    return [schemas.CheckOut(name=c.name, ok=c.ok, detail=c.detail) for c in checks]


@router.get("/analytics/money-supply")
def money_supply(db: Db, deployment: DeploymentDep) -> schemas.MoneySupplyOut:
    report = reports.money_supply(db, deployment.addresses.get("HalBuyer", "").lower() or None)
    return schemas.MoneySupplyOut(
        total_minted=wei(report.total_minted),
        total_held=wei(report.total_held),
        minted_by_reason={k: wei(v) for k, v in report.minted_by_reason.items()},
        held_by_group={k: wei(v) for k, v in report.held_by_group.items()},
        service_fees_paid=wei(report.service_fees_paid),
        checks=_checks(report.checks),
    )


@router.get("/analytics/stock")
def stock(db: Db) -> schemas.StockOut:
    report = reports.stock(db)
    return schemas.StockOut(
        total=schemas.StockRowOut(**asdict(report.total)),
        by_crop=[
            schemas.CropStockOut(crop_id=crop_id, stock=schemas.StockRowOut(**asdict(row)))
            for crop_id, row in sorted(report.by_crop.items())
        ],
        checks=_checks(report.checks),
    )


@router.get("/analytics/prices")
def prices(db: Db) -> schemas.PricesOut:
    """Reference prices up to today. The simulation plans the whole series in advance; later days are
    not shown, since no participant could know them yet (ADR-0004)."""
    series: dict[tuple[int, int], list[schemas.PricePointOut]] = defaultdict(list)
    for obs in db.scalars(
        select(PriceObservation)
        .where(PriceObservation.day <= today(db))
        .order_by(PriceObservation.crop_id, PriceObservation.grade, PriceObservation.day)
    ):
        series[(obs.crop_id, obs.grade)].append(
            schemas.PricePointOut(day=obs.day, price_per_gram=wei(obs.price_per_gram_wei), source=obs.source)
        )
    hal_daily = db.execute(
        select(
            HalPurchase.day,
            HalPurchase.crop_id,
            func.sum(HalPurchase.grams),
            func.sum(HalPurchase.total_price),
        )
        .group_by(HalPurchase.day, HalPurchase.crop_id)
        .order_by(HalPurchase.day, HalPurchase.crop_id)
    )
    return schemas.PricesOut(
        series=[
            schemas.PriceSeriesOut(crop_id=crop_id, grade=grade, points=points)
            for (crop_id, grade), points in series.items()
        ],
        hal_daily=[
            schemas.HalDayOut(day=day, crop_id=crop_id, grams=int(grams), total_price=wei(total))
            for day, crop_id, grams, total in hal_daily
        ],
    )


@router.get("/hal/products")
def hal_products(db: Db) -> list[schemas.HalProductOut]:
    day = today(db)
    fills = {
        (f.crop_id, f.grade): f.grams for f in db.scalars(select(HalDailyFill).where(HalDailyFill.day == day))
    }
    return [
        schemas.HalProductOut(
            crop_id=p.crop_id,
            grade=p.grade,
            ref_price_per_gram=wei(p.ref_price_per_gram),
            daily_limit_grams=p.daily_limit_grams,
            slope_bps=p.slope_bps,
            bought_today=fills.get((p.crop_id, p.grade), 0),
            ref_source_day=p.ref_source_day,
            ref_source_hash=p.ref_source_hash,
            ref_admin_override=p.ref_admin_override,
        )
        for p in db.scalars(select(HalProduct).order_by(HalProduct.crop_id, HalProduct.grade))
    ]


@router.get("/hal/purchases")
def hal_purchases(db: Db, page: PageDep, seller: str | None = None) -> list[schemas.HalPurchaseOut]:
    """Newest first, keyset paged (`limit`, `after`, `X-Next-Cursor`); the cursor is `block-logIndex`."""
    query = select(HalPurchase)
    if seller:
        query = query.where(HalPurchase.seller == normalize_address(seller))
    if (after := page.after_event()) is not None:
        query = query.where(tuple_(HalPurchase.block_number, HalPurchase.log_index) < after)
    order = (HalPurchase.block_number.desc(), HalPurchase.log_index.desc())
    rows = db.scalars(query.order_by(*order).limit(page.fetch)).all()
    return [
        schemas.HalPurchaseOut(
            seller=p.seller,
            lot_id=p.lot_id,
            crop_id=p.crop_id,
            grade=p.grade,
            day=p.day,
            grams=p.grams,
            total_price=wei(p.total_price),
            block_number=p.block_number,
        )
        for p in page.take(rows, lambda p: f"{p.block_number}-{p.log_index}")
    ]
