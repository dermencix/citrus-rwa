"""Climatology: the rules run over past years, aligned on the marketing year (1 Sep), and averaged.

As-of: callers pass only years before the one being played, so an expectation never contains the
weather it is about to meet (`tests/risk/test_calendar.py`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from citrus.risk import rules
from citrus.risk.params import RiskParams
from citrus.risk.weather import Archive

FIRST_REFERENCE_YEAR = 1990  # first marketing year of the hourly archive
FROST_C = 0.0
HARD_FROST_C = -2.0
RAIN_DAY_MM = 2.0
HEAT_C = 35.0


def season_days(year: int, first_offset: int, last_offset: int) -> list[date]:
    """Calendar days of offsets `first..last` from 1 September of marketing year `year`."""
    start = date(year, 9, 1)
    return [start + timedelta(days=o) for o in range(first_offset, last_offset + 1)]


def first_offset(p: RiskParams, window: tuple[int, int]) -> int:
    """Where a path starts: the fruit's exposure or the window, whichever is earlier."""
    return min(p.exposure_from, window[0])


def stack(
    archive: Archive, years: Sequence[int], first: int, last: int
) -> tuple[np.ndarray, np.ndarray, tuple[int, ...]]:
    """(temps (Y, n, 24), rain (Y, n), used years): years with complete data only."""
    temps, rain, used = [], [], []
    for y in years:
        days = season_days(y, first, last)
        if not archive.complete(days):
            continue
        t, r = archive.arrays(days)
        temps.append(t)
        rain.append(r)
        used.append(y)
    if not used:
        return np.zeros((0, last - first + 1, 24)), np.zeros((0, last - first + 1)), ()
    return np.stack(temps), np.stack(rain), tuple(used)


@dataclass(frozen=True)
class Expected:
    """Mean over reference years, per window day."""

    years: tuple[int, ...]
    survival: np.ndarray  # (m,)
    grades: np.ndarray  # (m, 3)
    p_rain: np.ndarray  # (m,) share of years in which the day is not harvestable
    p_frost: np.ndarray  # (m,) share of years with a damaging frost night on the day
    p_crack: np.ndarray  # (m,)


def reference_years(before: int, first: int = FIRST_REFERENCE_YEAR) -> list[int]:
    return list(range(first, before))


def climatology(
    archive: Archive,
    p: RiskParams,
    window: tuple[int, int],
    years: Sequence[int],
    base_grades: Sequence[float],
    rain_block_mm: float,
) -> Expected:
    """Expected path of a crop whose window is `window` (offsets from 1 Sep) over `years`."""
    first = first_offset(p, window)
    temps, rain, used = stack(archive, years, first, window[1])
    if not used:
        raise ValueError(f"no complete reference year among {list(years)[:3]}…")
    path = rules.path(p, temps, rain, window[0] - first, np.asarray(base_grades), rain_block_mm)
    return Expected(
        years=used,
        survival=path.survival.mean(axis=0),
        grades=path.grades.mean(axis=0),
        p_rain=(~path.harvestable).mean(axis=0),
        p_frost=(path.frost_dh > 0).mean(axis=0),
        p_crack=path.cracked.mean(axis=0),
    )


@dataclass(frozen=True)
class WeekRisk:
    week: int  # 0 = the week starting 1 September
    p_frost: float  # share of years with a night <= 0 degC in the week (reanalysis grid)
    p_hard_frost: float  # ... <= -2 degC
    rain_day_share: float  # share of days with >= 2 mm
    p_heat: float  # share of years with a day >= 35 degC in the week


def weekly_calendar(
    daily: Mapping[date, tuple[float | None, float | None, float | None]], years: Sequence[int]
) -> list[WeekRisk]:
    """From daily (tmax, tmin, rain) over the marketing years `years` (complete weeks only)."""
    out: list[WeekRisk] = []
    for week in range(52):
        frost = hard = heat = 0
        rain_days = days_seen = years_seen = 0
        for y in years:
            days = season_days(y, week * 7, week * 7 + 6)
            rows = [daily.get(d) for d in days]
            if any(r is None or r[0] is None or r[1] is None or r[2] is None for r in rows):
                continue
            tmax = [float(r[0]) for r in rows if r is not None and r[0] is not None]
            tmin = [float(r[1]) for r in rows if r is not None and r[1] is not None]
            rain = [float(r[2]) for r in rows if r is not None and r[2] is not None]
            years_seen += 1
            frost += min(tmin) <= FROST_C
            hard += min(tmin) <= HARD_FROST_C
            heat += max(tmax) >= HEAT_C
            rain_days += sum(r >= RAIN_DAY_MM for r in rain)
            days_seen += len(rain)
        if not years_seen:
            continue
        out.append(
            WeekRisk(
                week=week,
                p_frost=frost / years_seen,
                p_hard_frost=hard / years_seen,
                rain_day_share=rain_days / days_seen,
                p_heat=heat / years_seen,
            )
        )
    return out
