"""Real data in the simulation (M5, ADR-0003): reference prices from the weekly real hal.gov.tr
series (`replay` / `bootstrap`) and season weather from Open-Meteo (`replay`).

Unlike `model`, this module reads the database (the normalized market and weather tables). It is
still deterministic: the same data and seed give the same series, and `data_hash` names the data.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Any

from numpy.random import Generator
from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.data.series import (
    WeeklySeries,
    WeekPoint,
    content_hash,
    monday,
    season_features,
    weather_factor,
    weekly_real_prices,
    weekly_real_series,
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

    def fill_stats(self) -> dict[str, int]:
        """How much of the series rests on observations: the real weeks replayed with no in-season price
        of their own, and the furthest a filled week is from the real week it was scaled from."""
        filled = {
            monday(self.real_date[d]): self.week[d].week for d, src in self.source.items() if src != "halgov"
        }
        return {
            "filled_days": sum(1 for src in self.source.values() if src != "halgov"),
            "filled_weeks": len(filled),
            "max_fill_distance_days": max((abs((w - real).days) for real, w in filled.items()), default=0),
        }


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


# A real marketing year may be drawn by `bootstrap` only if the source covers it. Judged on the source
# (any citrus row on a trade day), not per crop: a seasonal crop has no trades for months, which is real
# data, not a gap. The series is weekly, so coverage counts weeks; the gap counts days, including the
# days before the year's first and after its last trade date (ADR-0003 addendum).
MIN_WEEK_COVERAGE = 0.9  # share of the year's Monday weeks with at least one trade day
MAX_GAP_DAYS = 7  # longest run of days without a trade day


@dataclass(frozen=True, slots=True)
class YearCoverage:
    year: int
    weeks: int  # Monday weeks (overlapping the year) with at least one trade day
    weeks_total: int
    longest_gap_days: int

    @property
    def eligible(self) -> bool:
        return self.weeks >= MIN_WEEK_COVERAGE * self.weeks_total and self.longest_gap_days <= MAX_GAP_DAYS


def year_coverage(trade_days: set[date], year: int) -> YearCoverage:
    """How well the trade days cover marketing year `year` (1 Sep - 31 Aug)."""
    start, end = _marketing_year_start(year), _marketing_year_start(year + 1) - timedelta(days=1)
    inside = sorted(d for d in trade_days if start <= d <= end)
    edges = [start - timedelta(days=1), *inside, end + timedelta(days=1)]
    gap = max((b - a).days - 1 for a, b in pairwise(edges))
    weeks_total = (monday(end) - monday(start)).days // 7 + 1
    return YearCoverage(year, len({monday(d) for d in inside}), weeks_total, gap)


def data_years(s: Session) -> list[int]:
    """Marketing years the hal.gov.tr data covers well enough for `bootstrap` (see `MIN_WEEK_COVERAGE`
    and `MAX_GAP_DAYS`). A year missing in the middle of the source is not one, though it lies
    between the first and the last trade date."""
    days = set(
        s.scalars(select(MarketPrice.trade_date).where(MarketPrice.source == halgov.SOURCE).distinct())
    )
    if not days:
        return []
    first, last = min(days), max(days)
    return [y for y in range(first.year - 1, last.year + 1) if year_coverage(days, y).eligible]


def crop_series(s: Session, sc: ScenarioV2, crop: CropSpecV2) -> WeeklySeries:
    """The crop's weekly points with the rows behind each week, from one read (feed evidence)."""
    if crop.market_series is None:
        raise RealDataError(f"{crop.code}: no market_series in the scenario")
    return weekly_real_series(
        s,
        crop.market_series,
        base_month=sc.prices.base_month,
        min_weekly_volume_t=sc.prices.min_weekly_volume_t,
    )


def price_evidence(
    sc: ScenarioV2,
    crop: CropSpecV2,
    day: int,
    prices: dict[int, int],
    source: str,
    week: WeekPoint | None,
    rows: dict[date, list[list[str]]],
) -> dict[str, Any]:
    """What a feed report stands on; its keccak hash is the report's sourceHash (ADR-0003). A real
    week's rows are the ones its price was computed from (`crop_series`), not read again at publish
    time, so the published price can be recomputed from the evidence and the CPI."""
    payload: dict[str, Any] = {
        "kind": source,
        "scenario": sc.name,
        "crop": crop.code,
        "day": day,
        "prices_wei_per_gram": {str(g): str(p) for g, p in prices.items()},
    }
    if week is not None and crop.market_series is not None:
        payload |= {
            "market_series": crop.market_series.model_dump(mode="json"),
            "base_month": sc.prices.base_month.isoformat(),
            "week": week.week.isoformat(),
            "nominal_tl_per_kg": str(week.nominal),
            "real_tl_per_kg": str(week.real),
            "volume_kg": str(week.volume_kg),
        }
        if source == "halgov":
            payload["rows"] = rows.get(week.week, [])
    return payload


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
