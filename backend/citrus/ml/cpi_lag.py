"""Experiment (not production): how much the CPI publication lag matters to the price forecasts.

The stored series (ADR-0003/0004) deflates a week with its own month's CPI, which TÜİK publishes about
a month later. Here a second, real-time series deflates each week only with the latest index already
published on the day the week completes (its decision day). The TCMB source has no publication dates,
so a fixed rule is used: the CPI of month m is published on PUBLICATION_DAY of month m+1 (TÜİK's
usual calendar). The real-time series is strict: a week keeps the deflator of its own decision day
even after the right index appears (no vintages), so it never uses an index published later.

Both series go through the same `evaluate.run` (same seed, cutoffs, families, validation-only
selection). Forecasts are scored twice: against their own series' target, and on a common target
(the stored series' realized ratio and origin price) so the two are compared on the same rows.
Nothing is stored; `citrus ml cpi-lag` writes a text report only.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

import numpy as np

from citrus.data.series import WeekPoint
from citrus.ml.evaluate import PERIODS, Evaluation, Forecast
from citrus.ml.features import Context, CropWeeks, complete_by, target_week
from citrus.ml.models import MEDIAN

PUBLICATION_DAY = 3  # CPI of month m: published on the 3rd of month m+1


def cpi_month(week: date) -> date:
    """The CPI month of a week: the month of its Thursday (as in `weekly_real_prices`)."""
    return (week + timedelta(days=3)).replace(day=1)


def published_by(day: date, cpi: dict[date, Decimal]) -> date | None:
    """The latest CPI month already published on `day` under the fixed lag rule: the month before
    `day`'s month from its PUBLICATION_DAY on, two months back before that."""
    back = 1 if day.day >= PUBLICATION_DAY else 2
    months = day.year * 12 + day.month - 1 - back
    latest = date(months // 12, months % 12 + 1, 1)
    known = [k for k in cpi if k <= latest]
    return max(known) if known else None


def decision_day(week: date) -> date:
    """The day a week's price is known and a forecast from it is made: the day after it completes."""
    return complete_by(week) + timedelta(days=1)


def realtime_points(points: Sequence[WeekPoint], cpi: dict[date, Decimal], base: date) -> list[WeekPoint]:
    """The same weeks deflated with the index known on each week's decision day. Weeks before the
    first published index are dropped."""
    out: list[WeekPoint] = []
    for p in points:
        month = published_by(decision_day(p.week), cpi)
        if month is None:
            continue
        real = (p.nominal * cpi[base.replace(day=1)] / cpi[month]).quantize(Decimal("0.0001"))
        out.append(replace(p, real=real, cpi_carried=month != cpi_month(p.week)))
    return out


def realtime_context(ctx: Context, crops: Sequence[CropWeeks]) -> Context:
    """The context with the real-time crops (the market group reads them)."""
    return replace(ctx, crops=tuple(crops))


@dataclass(frozen=True, slots=True)
class Cell:
    horizon: int
    period: str
    crossing: bool  # origin and target week are in different CPI months
    n: int
    mae_final: float  # the stored series' forecasts, its own target
    mae_realtime: float  # the real-time series' forecasts, its own target
    mae_realtime_common: float  # the real-time forecasts on the stored series' target and price


def _period(year: int) -> str | None:
    return next((name for name, (lo, hi) in PERIODS.items() if lo <= year <= hi), None)


def compare(final: Evaluation, realtime: Evaluation, family: dict[int, str]) -> list[Cell]:
    """MAE (base-month TL/kg) per horizon × period × month crossing, for `family[h]` in both runs,
    on the rows both runs forecast with a known target."""
    rt: dict[tuple[str, date, int], Forecast] = {
        (f.crop, f.origin, f.horizon): f for f in realtime.forecasts if f.family == family.get(f.horizon)
    }
    acc: dict[tuple[int, str, bool], list[tuple[float, float, float]]] = defaultdict(list)
    for f in final.forecasts:
        if f.family != family.get(f.horizon) or f.actual is None:
            continue
        g = rt.get((f.crop, f.origin, f.horizon))
        if g is None or g.actual is None:
            continue
        period = _period(f.origin.year)
        if period is None:
            continue
        crossing = cpi_month(f.origin) != cpi_month(target_week(f.origin, f.horizon))
        actual = f.origin_price * np.exp(f.actual)
        err_final = abs(actual - f.origin_price * np.exp(f.q[MEDIAN]))
        err_rt = abs(g.origin_price * np.exp(g.actual) - g.origin_price * np.exp(g.q[MEDIAN]))
        err_common = abs(actual - f.origin_price * np.exp(g.q[MEDIAN]))
        acc[(f.horizon, period, crossing)].append((err_final, err_rt, err_common))
    cells: list[Cell] = []
    for (h, period, crossing), errs in sorted(
        acc.items(), key=lambda kv: (kv[0][0], _order(kv[0][1]), kv[0][2])
    ):
        a = np.array(errs)
        cells.append(Cell(h, period, crossing, len(errs), *(float(x) for x in a.mean(axis=0))))
    return cells


def _order(period: str) -> int:
    return list(PERIODS).index(period)


def series_gap(final: Sequence[CropWeeks], realtime: Sequence[CropWeeks]) -> tuple[float, float]:
    """Mean and max |log(real-time / stored)| over the weeks both series have."""
    gaps: list[float] = []
    for a, b in zip(final, realtime, strict=True):
        gaps += [abs(float(np.log(b.price[w] / a.price[w]))) for w in a.price if w in b.price]
    return (float(np.mean(gaps)), float(np.max(gaps))) if gaps else (0.0, 0.0)


def report_lines(
    cells: Sequence[Cell], family: dict[int, str], selected_rt: dict[int, str], gap: tuple[float, float]
) -> list[str]:
    lines = [
        "CPI publication lag (experiment; nothing stored). MAE in base-month TL/kg.",
        f"rule: CPI of month m is known from day {PUBLICATION_DAY} of m+1; each week deflated with the "
        "index known when it completes",
        f"series gap |log(real-time/stored)|: mean {gap[0]:.4f}, max {gap[1]:.4f}",
        "family per horizon (validation choice of the stored series): "
        + ", ".join(f"{h}w {f}" for h, f in sorted(family.items()))
        + "; real-time series would choose: "
        + ", ".join(f"{h}w {f}" for h, f in sorted(selected_rt.items())),
        "",
        f"{'h':>2} {'period':<10} {'month':<8} {'n':>5} {'stored':>8} {'realtime':>9} "
        f"{'rt->stored':>11} {'diff':>7}",
    ]
    for c in cells:
        lines.append(
            f"{c.horizon:>2} {c.period:<10} {'crosses' if c.crossing else 'same':<8} {c.n:>5} "
            f"{c.mae_final:>8.3f} {c.mae_realtime:>9.3f} {c.mae_realtime_common:>11.3f} "
            f"{c.mae_realtime_common - c.mae_final:>+7.3f}"
        )
    lines += [
        "",
        "stored: the stored series' forecasts on its own target. realtime: the real-time series' forecasts "
        "on its own target. rt->stored: the real-time forecasts (median log ratio) on the stored series' "
        "target and origin price, the same rows as 'stored'; diff = rt->stored - stored.",
    ]
    return lines
