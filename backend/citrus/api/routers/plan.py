"""Harvest recommendation for the decision panel (M6.4, ADR-0007).

Read-only. The recommendation is what `citrus simulate` computed as of the season's opening (only
data known then); before that day the API answers `not_yet`. "Recommendation vs realized" appears
only once the season is finalized and the realized values were written (`simulate` or
`citrus plan track`). The API only sums and averages stored numbers.
"""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, IdPath, today
from citrus.db.models import HarvestRecommendation, HarvestRecommendationDay, Season, TreeSeason

router = APIRouter(tags=["plan"])

LABEL = "decision_support"


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


@router.get("/seasons/{season_id}/plan")
def season_plan(season_id: IdPath, db: Db, account: str | None = None) -> schemas.SeasonPlanOut:
    season = db.get(Season, season_id)
    if season is None:
        raise HTTPException(404, "unknown season")
    out = schemas.SeasonPlanOut(season_id=season_id, enabled=False, label=LABEL)
    rec = db.get(HarvestRecommendation, (season.crop_id, season.marketing_year))
    if rec is None:
        out.reason = "off"
        return out
    if today(db) < rec.as_of_day:
        out.reason = "not_yet"  # as-of: nothing before the season opens
        out.as_of_day = rec.as_of_day
        return out
    out.enabled = True
    out.source = rec.source
    out.as_of_day, out.as_of_date = rec.as_of_day, rec.as_of_date
    out.model = schemas.PlanModelOut(
        version=rec.model_version,
        input_hash=rec.input_hash,
        scenarios=rec.scenarios,
        weather_from=rec.weather_from,
        weather_to=rec.weather_to,
        price_years=list(rec.price_years),
        alpha=float(rec.alpha),
    )
    rows = db.scalars(
        select(HarvestRecommendationDay)
        .where(
            HarvestRecommendationDay.crop_id == season.crop_id,
            HarvestRecommendationDay.marketing_year == season.marketing_year,
        )
        .order_by(HarvestRecommendationDay.day)
    )
    out.days = [
        schemas.PlanDayOut(
            day=r.day,
            mean=float(r.mean),
            tail90=float(r.tail90),
            tail95=float(r.tail95),
            p_loss=float(r.p_loss),
            price_b=float(r.price_b),
            survival=float(r.survival),
            quality=float(r.quality),
            p_rain=float(r.p_rain),
        )
        for r in rows
    ]
    splits = sorted(rec.splits.items(), key=lambda kv: float(kv[0]))
    out.splits = [
        schemas.PlanSplitOut(
            lam=float(lam),
            days=[schemas.PlanShareOut(day=int(d), share=float(x)) for d, x in v["days"]],
            mean=float(v["mean"]),
            tail=float(v["tail"]),
        )
        for lam, v in splits
    ]
    if season.state == "Finalized" and rec.realized:
        value = {int(d): float(v) for d, v in rec.realized}
        trees = list(db.scalars(select(TreeSeason).where(TreeSeason.season_id == season_id)))
        chosen = [value[t.harvest_day] for t in trees if t.harvest_day in value]
        mine = [
            value[t.harvest_day]
            for t in trees
            if account and t.beneficiary == account.lower() and t.harvest_day in value
        ]
        best_day = max(value, key=lambda d: (value[d], -d))
        out.tracking = schemas.PlanTrackOut(
            splits={lam: sum(float(x) * value.get(int(d), 0.0) for d, x in v["days"]) for lam, v in splits},
            chosen_all=_mean(chosen),
            chosen_mine=_mean(mine),
            earliest=value[min(value)],
            best=value[best_day],
            best_day=best_day,
            days=[schemas.PlanValueOut(day=d, value=v) for d, v in sorted(value.items())],
        )
    return out
