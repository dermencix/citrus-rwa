"""Database side of `citrus ml`: read the weekly series and feature inputs, write an evaluation."""

import hashlib
from collections.abc import Sequence
from dataclasses import asdict
from decimal import Decimal

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from citrus.data.series import content_hash, weekly_real_prices
from citrus.data.sources.openmeteo import PRODUCING_REGIONS
from citrus.db.models import CpiMonthly, FxDaily, MlEvaluation, PriceForecast, SupplyAnnual, WeatherDaily
from citrus.ml.evaluate import Evaluation
from citrus.ml.features import ALL_GROUPS, Context, CropWeeks, Supply, Weather
from citrus.simulation.scenario import ScenarioV2


def _hash(rows: Sequence[object]) -> str:
    return "0x" + hashlib.sha256(";".join(repr(tuple(r)) for r in rows).encode()).hexdigest()  # type: ignore[arg-type]


def _weather(s: Session, location: str) -> tuple[Weather, str]:
    rows = s.execute(
        select(WeatherDaily.day, WeatherDaily.tmax, WeatherDaily.tmin, WeatherDaily.precipitation)
        .where(WeatherDaily.location == location)
        .order_by(WeatherDaily.day)
    ).all()
    weather = {
        d: (
            None if tmax is None else float(tmax),
            None if tmin is None else float(tmin),
            None if p is None else float(p),
        )
        for d, tmax, tmin, p in rows
    }
    return weather, _hash(rows)


def load_inputs(s: Session, sc: ScenarioV2) -> tuple[list[CropWeeks], Context, str]:
    """The scenario crops' weekly real series, every feature input (orchard and producing-area
    weather, USD/TRY, CPI, USDA supply) and one hash over all of it. The context has every group on;
    `Context.with_groups` narrows it."""
    crops: list[CropWeeks] = []
    parts: list[str] = []
    supply_of: dict[str, str] = {}
    for crop in sc.crops:
        if crop.market_series is None:
            continue
        points = weekly_real_prices(
            s,
            crop.market_series,
            base_month=sc.prices.base_month,
            min_weekly_volume_t=sc.prices.min_weekly_volume_t,
        )
        crops.append(CropWeeks.from_points(crop.code, points))
        parts.append(f"{crop.code}={content_hash(points)}")
        if crop.market_series.supply is not None:
            supply_of[crop.code] = crop.market_series.supply
    if not crops:
        raise ValueError(f"{sc.name}: no crop with market_series")
    weather, h = _weather(s, sc.weather.location)
    parts.append(f"weather:{sc.weather.location}={h}")
    regions: dict[str, Weather] = {}
    for location in PRODUCING_REGIONS:
        w, h = _weather(s, location)
        if w:
            regions[location] = w
            parts.append(f"region:{location}={h}")
    fx_rows = s.execute(select(FxDaily.day, FxDaily.usd_try).order_by(FxDaily.day)).all()
    fx = {d: float(v) for d, v in fx_rows if v is not None}
    parts.append(f"fx={_hash(fx_rows)}")
    cpi_rows = s.execute(select(CpiMonthly.month, CpiMonthly.index).order_by(CpiMonthly.month)).all()
    cpi = {m: float(v) for m, v in cpi_rows}
    parts.append(f"cpi={_hash(cpi_rows)}")
    sup_rows = s.execute(
        select(
            SupplyAnnual.commodity, SupplyAnnual.market_year, SupplyAnnual.attribute, SupplyAnnual.value_kt
        ).order_by(SupplyAnnual.commodity, SupplyAnnual.attribute, SupplyAnnual.market_year)
    ).all()
    by_commodity: dict[str, Supply] = {}
    for commodity, year, attribute, value in sup_rows:
        sup = by_commodity.setdefault(commodity, Supply())
        if attribute == "production":
            sup.production[year] = float(value)
        elif attribute == "exports":
            sup.exports[year] = float(value)
    parts.append(f"supply={_hash(sup_rows)}")
    ctx = Context(
        weather=weather,
        groups=ALL_GROUPS,
        regions=regions,
        fx=fx,
        cpi=cpi,
        supply={code: by_commodity[c] for code, c in supply_of.items() if c in by_commodity},
        crops=crops,
    )
    data_hash = "0x" + hashlib.sha256(",".join(parts).encode()).hexdigest()
    return crops, ctx, data_hash


def _dec(v: float, places: str = "0.000001") -> Decimal:
    return Decimal(repr(v)).quantize(Decimal(places))


def save(s: Session, ev: Evaluation) -> int:
    row = MlEvaluation(
        data_hash=ev.data_hash,
        config=ev.config,
        metrics=[asdict(m) for m in ev.metrics],
        selected={str(h): f for h, f in ev.selected.items()},
    )
    s.add(row)
    s.flush()
    batch: list[dict[str, object]] = []
    for f in ev.forecasts:
        q05, q10, q50, q90, q95 = (_dec(v) for v in f.q)
        batch.append(
            {
                "evaluation_id": row.id,
                "crop_code": f.crop,
                "origin_week": f.origin,
                "horizon_weeks": f.horizon,
                "family": f.family,
                "cutoff": f.cutoff,
                "origin_real": _dec(f.origin_price, "0.0001"),
                "q05": q05,
                "q10": q10,
                "q50": q50,
                "q90": q90,
                "q95": q95,
                "actual": None if f.actual is None else _dec(f.actual),
            }
        )
    for i in range(0, len(batch), 5_000):
        s.execute(insert(PriceForecast).values(batch[i : i + 5_000]))
    return row.id


def latest(s: Session) -> MlEvaluation | None:
    return s.scalars(select(MlEvaluation).order_by(MlEvaluation.id.desc()).limit(1)).first()


def forecast_hash(forecasts: Sequence[object]) -> str:
    """Stable hash of an evaluation's forecasts (determinism checks)."""
    payload = ";".join(repr(asdict(f)) for f in forecasts)  # type: ignore[arg-type]
    return "0x" + hashlib.sha256(payload.encode()).hexdigest()
