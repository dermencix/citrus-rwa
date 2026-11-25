"""Harvest risk (M6.2, ADR-0005): a season's expected day-by-day risk and a weekly weather calendar.

Read-only and as-of: the season risk is the climatology `citrus simulate` stored from the years before
the one being played (never its realized weather); the calendar averages only marketing years that
ended before the real date the scenario is replaying today.
"""

from datetime import date, timedelta

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, IdPath, today
from citrus.db.models import HarvestRiskDay, PriceObservation, Season, WeatherDaily
from citrus.risk.calendar import FIRST_REFERENCE_YEAR, weekly_calendar

router = APIRouter(tags=["risk"])

LABEL = "unvalidated_rule_model"


@router.get("/seasons/{season_id}/risk")
def season_risk(season_id: IdPath, db: Db) -> schemas.SeasonRiskOut:
    season = db.get(Season, season_id)
    if season is None:
        raise HTTPException(404, "unknown season")
    rows = list(
        db.scalars(
            select(HarvestRiskDay)
            .where(
                HarvestRiskDay.crop_id == season.crop_id,
                HarvestRiskDay.marketing_year == season.marketing_year,
            )
            .order_by(HarvestRiskDay.day)
        )
    )
    out = schemas.SeasonRiskOut(season_id=season_id, enabled=bool(rows), label=LABEL)
    if not rows:
        out.reason = "off"
        return out
    out.profile = rows[0].profile
    out.reference_from, out.reference_to = rows[0].reference_from, rows[0].reference_to
    out.days = [
        schemas.RiskDayOut(
            day=r.day,
            survival=float(r.survival),
            p_a=float(r.p_a),
            p_b=float(r.p_b),
            p_c=float(r.p_c),
            p_rain=float(r.p_rain),
            p_frost=float(r.p_frost),
            p_crack=float(r.p_crack),
        )
        for r in rows
    ]
    return out


def _marketing_year(d: date) -> int:
    return d.year if d.month >= 9 else d.year - 1


@router.get("/analytics/risk-calendar")
def risk_calendar(db: Db, location: str = "kumluca") -> schemas.RiskCalendarOut:
    now = today(db)
    real = db.scalars(select(PriceObservation.real_date).where(PriceObservation.day == now).limit(1)).first()
    out = schemas.RiskCalendarOut(location=location, available=False)
    if real is None:
        out.reason = "synthetic_weather"
        return out
    played = _marketing_year(real)
    daily = {
        d: (
            None if a is None else float(a),
            None if b is None else float(b),
            None if r is None else float(r),
        )
        for d, a, b, r in db.execute(
            select(WeatherDaily.day, WeatherDaily.tmax, WeatherDaily.tmin, WeatherDaily.precipitation).where(
                WeatherDaily.location == location, WeatherDaily.day < date(played, 9, 1)
            )
        )
    }
    years = list(range(FIRST_REFERENCE_YEAR, played))
    weeks = weekly_calendar(daily, years)
    if not weeks:
        out.reason = "no_weather"
        return out
    out.available = True
    out.played_year = played
    out.reference_from, out.reference_to = years[0], years[-1]
    start = date(played, 9, 1)
    out.today_week = (real - start).days // 7  # M8.6: where today falls (the terminal's strip)
    out.weeks = [
        schemas.WeekRiskOut(
            week=w.week,
            start=start + timedelta(weeks=w.week),
            p_frost=w.p_frost,
            p_hard_frost=w.p_hard_frost,
            rain_day_share=w.rain_day_share,
            p_heat=w.p_heat,
        )
        for w in weeks
    ]
    return out
