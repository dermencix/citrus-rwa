"""Real data in the simulation (M5, ADR-0003): reference prices from the weekly real hal.gov.tr
series (`replay` / `bootstrap`) and season weather from Open-Meteo (`replay`).

Unlike `model`, this module reads the database (the normalized market and weather tables). It is
still deterministic: the same data and seed give the same series, and `data_hash` names the data.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from numpy.random import Generator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from citrus.data.series import (
    WeekPoint,
    content_hash,
    monday,
    season_features,
    weather_factor,
    weekly_real_prices,
    wei_per_gram,
)
from citrus.data.sources import halgov
from citrus.db.models import MarketPrice
from citrus.simulation import model
from citrus.simulation.scenario import CropSpecV2, Grade, ScenarioV2, marketing_year_of_day


class RealDataError(RuntimeError):
    """The scenario asks for real data that is not in the database."""


@dataclass
class RealPrices:
    """Per (day, grade) reference price in SIM-wei/g, where it came from, and the week behind it."""

    prices: dict[tuple[int, int], int] = field(default_factory=dict)
    source: dict[int, str] = field(default_factory=dict)  # day -> "halgov" | "model-fill"
    week: dict[int, WeekPoint] = field(default_factory=dict)  # day -> real week used (or filled from)
    real_date: dict[int, date] = field(default_factory=dict)  # day -> the real date it replays
    series_hash: str = ""


def _marketing_year_start(year: int) -> date:
    return date(year, 9, 1)


def real_dates(sc: ScenarioV2, days: range, available_years: list[int], rng: Generator) -> dict[int, date]:
    """Scenario day -> the real date whose price it takes."""
    p = sc.prices
    if p.mode == "replay":
        assert p.replay_start is not None
        return {d: p.replay_start + timedelta(days=d) for d in days}
    # bootstrap: one real marketing year per scenario marketing year, drawn once per year in order.
    pool = [y for y in (p.bootstrap_years or available_years) if y in available_years]
    if not pool:
        raise RealDataError("bootstrap: no complete real marketing year in the data")
    chosen: dict[int, int] = {}
    out: dict[int, date] = {}
    for d in days:
        my, offset = marketing_year_of_day(sc, d)
        if my not in chosen:
            chosen[my] = pool[int(rng.integers(len(pool)))]
        start = _marketing_year_start(chosen[my])
        out[d] = min(
            start + timedelta(days=offset), _marketing_year_start(chosen[my] + 1) - timedelta(days=1)
        )
    return out


def data_years(s: Session) -> list[int]:
    """Marketing years (1 Sep - 31 Aug) entirely inside the hal.gov.tr coverage. Judged on the source,
    not per crop: a seasonal crop has no trades for months, which is real data, not a gap."""
    first, last = s.execute(
        select(func.min(MarketPrice.trade_date), func.max(MarketPrice.trade_date)).where(
            MarketPrice.source == halgov.SOURCE
        )
    ).one()
    if first is None or last is None:
        return []
    return [
        y
        for y in range(first.year - 1, last.year + 1)
        if first <= date(y, 9, 7) and date(y + 1, 8, 24) <= last
    ]


def crop_points(s: Session, sc: ScenarioV2, crop: CropSpecV2) -> list[WeekPoint]:
    if crop.market_series is None:
        raise RealDataError(f"{crop.code}: no market_series in the scenario")
    return weekly_real_prices(
        s,
        crop.market_series,
        base_month=sc.prices.base_month,
        min_weekly_volume_t=sc.prices.min_weekly_volume_t,
    )


def crop_prices(
    sc: ScenarioV2, crop: CropSpecV2, points: list[WeekPoint], days: range, rng: Generator, years: list[int]
) -> RealPrices:
    """`rng` must be the same stream for every crop, so `bootstrap` picks the same years for all."""
    in_season = {p.week: p for p in points if p.in_season}
    if not in_season:
        raise RealDataError(
            f"{crop.code}: no real prices; run `citrus data fetch halgov`, "
            "`citrus data ingest` and `citrus data check`"
        )
    when = real_dates(sc, days, years, rng)
    out = RealPrices()
    weeks_sorted = sorted(in_season)
    b = sc.hal.grade_factors_bps[Grade.B.value]
    mult = Decimal(str(sc.price_multiplier))
    used: dict[date, WeekPoint] = {}
    for d in days:
        week = monday(when[d])
        if week in in_season:
            point, real, src = in_season[week], in_season[week].real, "halgov"
        else:
            # Off season / gap: the nearest real week's level, shaped by the model's seasonal curve.
            nearest = min(weeks_sorted, key=lambda w: (abs((w - week).days), w))
            point = in_season[nearest]
            anchor_day = d + (nearest - week).days
            ratio = model.seasonal_factor(sc, crop, d) / model.seasonal_factor(sc, crop, anchor_day)
            real, src = point.real * Decimal(str(round(ratio, 6))), "model-fill"
        used[point.week] = point
        b_wei = wei_per_gram(real * mult)
        for grade in model.GRADES:
            out.prices[(d, grade)] = max(1, b_wei * sc.hal.grade_factors_bps[grade] // b)
        out.source[d] = src
        out.week[d] = point
        out.real_date[d] = when[d]
    out.series_hash = content_hash(used[w] for w in sorted(used))
    return out


def season_weather(s: Session, sc: ScenarioV2, season_index: int) -> tuple[float, int]:
    """Weather factor of the scenario's n-th season from the real year `weather.years[n % len]`."""
    w = sc.weather
    year = w.years[season_index % len(w.years)]
    [f] = season_features(s, w.location, [year])
    if not f.complete:
        raise RealDataError(f"weather {w.location} {year}: incomplete; run `citrus data fetch weather`")
    return weather_factor(f, w.rule), year


def marketing_year_of(d: date) -> int:
    """The marketing year (1 Sep - 31 Aug) a real date belongs to."""
    return d.year if d.month >= 9 else d.year - 1


def season_weather_of_year(s: Session, sc: ScenarioV2, year: int, *, frost: bool = True) -> float:
    """`weather.mode=dates`: the factor of real marketing year `year`. With `frost=False` the on-tree
    frost term is left out, because the harvest risk model counts frost day by day (ADR-0005)."""
    w = sc.weather
    [f] = season_features(s, w.location, [year])
    if not f.complete:
        raise RealDataError(f"weather {w.location} {year}: incomplete; run `citrus data fetch weather`")
    rule = w.rule if frost else w.rule.model_copy(update={"frost_per_day": 0.0})
    return weather_factor(f, rule)


def data_hash(parts: dict[str, str]) -> str:
    joined = ",".join(f"{k}={v}" for k, v in sorted(parts.items()))
    return "0x" + hashlib.sha256(joined.encode()).hexdigest()
