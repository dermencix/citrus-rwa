"""Price forecasts (M6.1, ADR-0004): the latest evaluation and the as-of forecast for a scenario day.

Read-only: forecasts are computed by `citrus ml run`. The forecast shown on day `d` starts from the
last real week complete by the real date `d` replays, and comes from a model whose cutoff precedes it,
so the page never knows more than a participant could on that day.
"""

import math
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import UINT16_MAX, UINT32_MAX, Db, today
from citrus.api.views import wei
from citrus.db.models import Crop, MlEvaluation, PriceForecast, PriceObservation

router = APIRouter(tags=["ml"])

GRADE_B = 2  # the national average grade (ADR-0003)
MAX_STALE_WEEKS = 2  # older than this, the crop is treated as out of season
MIDWEEK = timedelta(days=3)


def _latest(db: Db) -> MlEvaluation | None:
    return db.scalars(select(MlEvaluation).order_by(MlEvaluation.id.desc()).limit(1)).first()


@router.get("/ml/evaluation")
def evaluation(db: Db) -> schemas.MlEvaluationOut | None:
    ev = _latest(db)
    if ev is None:
        return None
    return schemas.MlEvaluationOut(
        id=ev.id,
        created_at=ev.created_at,
        data_hash=ev.data_hash,
        selected=ev.selected,
        periods=ev.config.get("periods", {}),
        cutoffs=ev.config.get("cutoffs", []),
        metrics=[schemas.MlMetricOut(**m) for m in ev.metrics],
    )


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _scaled(price_wei: int, log_ratio: Decimal) -> str:
    return wei(int(Decimal(price_wei) * Decimal(math.exp(float(log_ratio)))))


@router.get("/analytics/forecast")
def forecast(
    db: Db,
    crop_id: Annotated[int, Query(ge=0, le=UINT16_MAX)],
    day: Annotated[int | None, Query(ge=0, le=UINT32_MAX)] = None,
) -> schemas.ForecastOut:
    now = today(db)
    if day is not None and day > now:
        # The answer would include the planned (future) price of the origin week.
        raise HTTPException(400, "day is in the future")
    d = now if day is None else day
    out = schemas.ForecastOut(crop_id=crop_id, day=d, available=False)
    crop = db.get(Crop, crop_id)
    if crop is None:
        raise HTTPException(404, "unknown crop")
    ev = _latest(db)
    if ev is None:
        out.reason = "no_evaluation"
        return out
    obs = db.get(PriceObservation, (crop_id, GRADE_B, d))
    if obs is None:
        out.reason = "no_price"
        return out
    if obs.real_date is None:
        out.reason = "synthetic_prices"
        return out
    real = obs.real_date
    out.real_date = real
    selected = {int(h): f for h, f in ev.selected.items()}
    rows = db.scalars(
        select(PriceForecast).where(
            PriceForecast.evaluation_id == ev.id,
            PriceForecast.crop_code == crop.code,
            PriceForecast.origin_week <= real - timedelta(days=7),  # complete by `real`
            PriceForecast.origin_week >= _monday(real) - timedelta(weeks=MAX_STALE_WEEKS + 1),
        )
    ).all()
    rows = [r for r in rows if selected.get(r.horizon_weeks) == r.family]
    if not rows:
        out.reason = "off_season"
        return out
    origin = max(r.origin_week for r in rows)
    origin_obs = db.scalars(
        select(PriceObservation)
        .where(
            PriceObservation.crop_id == crop_id,
            PriceObservation.grade == GRADE_B,
            PriceObservation.day <= d,
            PriceObservation.real_date >= origin,
            PriceObservation.real_date <= origin + timedelta(days=6),
        )
        .order_by(PriceObservation.day.desc())
        .limit(1)
    ).first()
    if origin_obs is None:  # the scenario starts after the origin week
        out.reason = "no_price"
        return out
    base = int(origin_obs.price_per_gram_wei)
    out.available = True
    out.origin_week = origin
    out.origin_day = d + (origin + MIDWEEK - real).days
    out.origin_price_per_gram = wei(base)
    for r in sorted((r for r in rows if r.origin_week == origin), key=lambda r: r.horizon_weeks):
        target = origin + timedelta(weeks=r.horizon_weeks) + MIDWEEK
        out.points.append(
            schemas.ForecastPointOut(
                horizon=r.horizon_weeks,
                family=r.family,
                cutoff=r.cutoff,
                target_day=d + (target - real).days,
                q05=_scaled(base, r.q05),
                q10=_scaled(base, r.q10),
                q50=_scaled(base, r.q50),
                q90=_scaled(base, r.q90),
                q95=_scaled(base, r.q95),
            )
        )
    return out
