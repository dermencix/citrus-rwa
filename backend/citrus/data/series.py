"""Derived series (ADR-0003): weekly volume-weighted real prices per scenario crop and per-season
weather features with the rule-based weather -> yield factor.

Everything here only reads the normalized tables, so it is reproducible from the raw cache.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_FLOOR, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.data.sources import halgov
from citrus.data.specs import MarketSeriesSpec, WeatherRule
from citrus.db.models import CpiMonthly, MarketPrice, WeatherDaily

WEI_PER_SIM = 10**18
GRAMS_PER_KG = 1000


# ---------------------------------------------------------------------------- prices


@dataclass(frozen=True, slots=True)
class WeekPoint:
    week: date  # Monday
    nominal: Decimal  # TL/kg, volume-weighted over the week's rows
    real: Decimal  # base-month TL/kg
    volume_kg: Decimal
    days: int  # trade days with at least one row
    in_season: bool  # weekly volume >= threshold
    cpi_carried: bool  # the week's month has no published CPI yet; the latest index was used


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def cpi_by_month(s: Session) -> dict[date, Decimal]:
    return {m: i for m, i in s.execute(select(CpiMonthly.month, CpiMonthly.index))}


def _cpi_for(month: date, cpi: dict[date, Decimal], last: date) -> tuple[Decimal, bool]:
    if month in cpi:
        return cpi[month], False
    if month > last:
        return cpi[last], True
    raise ValueError(f"no CPI for {month:%Y-%m}")


@dataclass(frozen=True, slots=True)
class WeeklySeries:
    """Weekly points and, per week, the normalized rows they were computed from. Both come from one
    read, so a feed report's evidence always holds the rows behind its price."""

    points: list[WeekPoint]
    # Monday -> [trade_date, product, variety, kind, avg_price, volume, raw_file] as strings
    rows: dict[date, list[list[str]]]


def weekly_real_prices(
    s: Session,
    spec: MarketSeriesSpec,
    *,
    base_month: date,
    min_weekly_volume_t: Decimal = Decimal(20),
    start: date | None = None,
    end: date | None = None,
) -> list[WeekPoint]:
    """`weekly_real_series` without the rows."""
    return weekly_real_series(
        s, spec, base_month=base_month, min_weekly_volume_t=min_weekly_volume_t, start=start, end=end
    ).points


def weekly_real_series(
    s: Session,
    spec: MarketSeriesSpec,
    *,
    base_month: date,
    min_weekly_volume_t: Decimal = Decimal(20),
    start: date | None = None,
    end: date | None = None,
) -> WeeklySeries:
    """Weekly VWAP of the matching hal.gov.tr rows, deflated to `base_month` TL. Weeks are dated by
    their Monday; the week's CPI month is the month of its Thursday (ISO convention)."""
    cpi = cpi_by_month(s)
    if not cpi:
        raise ValueError("no CPI ingested; run `citrus data fetch cpi` and `citrus data ingest cpi`")
    base = base_month.replace(day=1)
    if base not in cpi:
        raise ValueError(f"no CPI for the base month {base:%Y-%m}")
    last_cpi = max(cpi)
    q = (
        select(
            MarketPrice.trade_date,
            MarketPrice.product,
            MarketPrice.variety,
            MarketPrice.kind,
            MarketPrice.avg_price,
            MarketPrice.volume,
            MarketPrice.raw_file,
        )
        .where(
            MarketPrice.source == halgov.SOURCE,
            MarketPrice.product.in_(spec.products),
            MarketPrice.kind.in_(spec.kinds),
            MarketPrice.excluded.is_(False),
        )
        .order_by(MarketPrice.trade_date, MarketPrice.product, MarketPrice.variety, MarketPrice.kind)
    )
    if spec.varieties:
        q = q.where(MarketPrice.variety.in_(spec.varieties))
    if start is not None:
        q = q.where(MarketPrice.trade_date >= start)
    if end is not None:
        q = q.where(MarketPrice.trade_date <= end)
    value: dict[date, Decimal] = defaultdict(Decimal)
    volume: dict[date, Decimal] = defaultdict(Decimal)
    days: dict[date, set[date]] = defaultdict(set)
    rows: dict[date, list[list[str]]] = defaultdict(list)
    for row in s.execute(q):
        day, price, vol = row.trade_date, row.avg_price, row.volume
        rows[monday(day)].append([str(v) for v in row])
        if price is None or vol is None or vol <= 0:
            continue
        w = monday(day)
        value[w] += price * vol
        volume[w] += vol
        days[w].add(day)
    threshold = min_weekly_volume_t * 1000
    out: list[WeekPoint] = []
    for w in sorted(volume):
        nominal = value[w] / volume[w]
        month = (w + timedelta(days=3)).replace(day=1)
        index, carried = _cpi_for(month, cpi, last_cpi)
        out.append(
            WeekPoint(
                week=w,
                nominal=nominal.quantize(Decimal("0.0001")),
                real=(nominal * cpi[base] / index).quantize(Decimal("0.0001")),
                volume_kg=volume[w],
                days=len(days[w]),
                in_season=volume[w] >= threshold,
                cpi_carried=carried,
            )
        )
    return WeeklySeries(out, dict(rows))


def wei_per_gram(real_tl_per_kg: Decimal, sim_per_tl: Decimal = Decimal(1)) -> int:
    """1 SIM = 1 base-month TL (ADR-0003): TL/kg -> SIM-wei/g, rounded down."""
    return int((real_tl_per_kg * sim_per_tl * WEI_PER_SIM / GRAMS_PER_KG).to_integral_value(ROUND_FLOOR))


def content_hash(points: Iterable[object]) -> str:
    """Stable 0x-sha256 over the canonical JSON of dataclass points (dates/decimals as strings)."""

    def row(p: object) -> dict[str, str]:
        return {k: str(getattr(p, k)) for k in p.__slots__}  # type: ignore[attr-defined]

    payload = json.dumps([row(p) for p in points], sort_keys=True, separators=(",", ":"))
    return "0x" + hashlib.sha256(payload.encode()).hexdigest()


def volume_price_elasticity(points: list[WeekPoint]) -> float | None:
    """OLS slope of log(real price) on log(volume) over in-season weeks; a rough supply response."""
    import math

    xs = [math.log(float(p.volume_kg)) for p in points if p.in_season]
    ys = [math.log(float(p.real)) for p in points if p.in_season]
    if len(xs) < 10:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx


# ---------------------------------------------------------------------------- weather


@dataclass(frozen=True, slots=True)
class SeasonFeatures:
    """Weather behind the harvest of marketing year `year` (e.g. 2026 = the 2026/27 crop):
    flowering in Apr-May of `year`, fruit on the tree through Oct `year` - Mar `year+1`, and the
    growing season's rain from Oct `year-1` to Sep `year`."""

    location: str
    year: int
    frost_days: int  # Tmin < 0 degC, Oct year .. Mar year+1
    min_tmin: Decimal | None
    flower_heat_days: int  # Tmax >= 35 degC, Apr-May year
    rain_mm: Decimal
    rain_ratio: Decimal | None  # rain / mean rain of the reference years
    complete: bool  # every day has its window's measurement: Tmin (frost), Tmax (flower), rain


def _windows(year: int) -> dict[str, tuple[date, date]]:
    return {
        "frost": (date(year, 10, 1), date(year + 1, 3, 31)),
        "flower": (date(year, 4, 1), date(year, 5, 31)),
        "rain": (date(year - 1, 10, 1), date(year, 9, 30)),
    }


def _load_weather(
    s: Session, location: str
) -> dict[date, tuple[Decimal | None, Decimal | None, Decimal | None]]:
    rows = s.execute(
        select(WeatherDaily.day, WeatherDaily.tmax, WeatherDaily.tmin, WeatherDaily.precipitation).where(
            WeatherDaily.location == location
        )
    )
    return {d: (tmax, tmin, p) for d, tmax, tmin, p in rows}


def season_features(
    s: Session, location: str, years: Iterable[int], *, reference_years: range = range(1995, 2025)
) -> list[SeasonFeatures]:
    weather = _load_weather(s, location)
    if not weather:
        raise ValueError(f"no weather for {location!r}; run `citrus data fetch weather` and ingest")

    def span(a: date, b: date) -> list[date]:
        return [a + timedelta(days=i) for i in range((b - a).days + 1)]

    def measured(days: list[date], column: int) -> bool:
        # A row without the measurement (an incomplete source answer) counts as a missing day.
        return all(d in weather and weather[d][column] is not None for d in days)

    def rain(year: int) -> tuple[Decimal, bool]:
        a, b = _windows(year)["rain"]
        days = span(a, b)
        total = sum((weather[d][2] or Decimal(0)) for d in days if d in weather)
        return Decimal(total), measured(days, 2)

    ref = [r for r, ok in (rain(y) for y in reference_years) if ok]
    normal = sum(ref, Decimal(0)) / len(ref) if ref else None
    out: list[SeasonFeatures] = []
    for year in years:
        w = _windows(year)
        frost_days_list = span(*w["frost"])
        flower_days = span(*w["flower"])
        tmins = [weather[d][1] for d in frost_days_list if d in weather and weather[d][1] is not None]
        frost = sum(1 for t in tmins if t is not None and t < 0)
        heat = sum(
            1
            for d in flower_days
            if d in weather and weather[d][0] is not None and weather[d][0] >= 35  # type: ignore[operator]
        )
        rain_mm, rain_ok = rain(year)
        complete = rain_ok and measured(frost_days_list, 1) and measured(flower_days, 0)
        out.append(
            SeasonFeatures(
                location=location,
                year=year,
                frost_days=frost,
                min_tmin=min((t for t in tmins if t is not None), default=None),
                flower_heat_days=heat,
                rain_mm=rain_mm.quantize(Decimal("0.1")),
                rain_ratio=(rain_mm / normal).quantize(Decimal("0.001")) if normal else None,
                complete=complete,
            )
        )
    return out


def weather_factor(f: SeasonFeatures, rule: WeatherRule = WeatherRule()) -> float:
    rain_dev = 0.0 if f.rain_ratio is None else max(-1.0, min(1.0, float(f.rain_ratio) - 1.0))
    raw = (
        1.0
        - rule.frost_per_day * f.frost_days
        - rule.heat_per_day * f.flower_heat_days
        + rule.rain_weight * rain_dev
    )
    return max(rule.floor, min(rule.cap, raw))
