"""Synthetic weekly series for the ML tests: no real data, deterministic."""

import math
from datetime import date, timedelta

import numpy as np

from citrus.ml.features import ALL_GROUPS, Context, CropWeeks, Supply

FIRST = date(2017, 6, 5)  # a Monday
LAST = date(2026, 8, 31)


def weeks(first: date = FIRST, last: date = LAST) -> list[date]:
    out, w = [], first
    while w <= last:
        out.append(w)
        w += timedelta(days=7)
    return out


def crops(seed: int = 7, last: date = LAST) -> list[CropWeeks]:
    """Three crops: one all-year, two seasonal (Oct-Apr and Mar-Aug), with a seasonal curve and noise."""
    rng = np.random.default_rng(seed)
    out: list[CropWeeks] = []
    for code, months, base in (
        ("ALLYEAR", set(range(1, 13)), 20.0),
        ("WINTER", {10, 11, 12, 1, 2, 3, 4}, 25.0),
        ("SUMMER", {3, 4, 5, 6, 7, 8}, 18.0),
    ):
        price: dict[date, float] = {}
        volume: dict[date, float] = {}
        z = 0.0
        for w in weeks(FIRST, last):
            z = 0.9 * z + float(rng.normal(0, 0.04))
            season = 0.15 * math.cos(2 * math.pi * w.timetuple().tm_yday / 365)
            v = 50_000.0 * (1 + 0.3 * float(rng.random()))
            volume[w] = v if w.month in months else 5_000.0
            if w.month in months:
                price[w] = base * math.exp(season + z)
        days = {w: 7 - (w.day % 3 == 0) for w in volume}  # an occasional holiday
        out.append(CropWeeks(code=code, price=price, volume=volume, days=days))
    return out


def weather(seed: int = 3, last: date = LAST) -> dict[date, tuple[float | None, float | None, float | None]]:
    rng = np.random.default_rng(seed)
    out: dict[date, tuple[float | None, float | None, float | None]] = {}
    d = FIRST - timedelta(days=60)
    while d <= last + timedelta(days=6):
        tmin = 8 + 8 * math.sin(2 * math.pi * (d.timetuple().tm_yday - 100) / 365) + float(rng.normal(0, 3))
        out[d] = (tmin + 10, tmin, max(0.0, float(rng.normal(1, 4))))
        d += timedelta(days=1)
    return out


def truncate(cs: list[CropWeeks], last: date) -> list[CropWeeks]:
    return [
        CropWeeks(
            code=c.code,
            price={w: p for w, p in c.price.items() if w <= last},
            volume={w: v for w, v in c.volume.items() if w <= last},
            days={w: d for w, d in c.days.items() if w <= last},
        )
        for c in cs
    ]


def truncate_weather(
    w: dict[date, tuple[float | None, float | None, float | None]], last: date
) -> dict[date, tuple[float | None, float | None, float | None]]:
    return {d: v for d, v in w.items() if d <= last}


def context(
    cs: list[CropWeeks] | None = None, last: date = LAST, groups: tuple[str, ...] = ALL_GROUPS
) -> Context:
    """Every feature input, synthetic: two producing areas, daily USD/TRY, monthly CPI, annual supply."""
    cs = cs if cs is not None else crops(last=last)
    rng = np.random.default_rng(11)
    fx: dict[date, float] = {}
    rate, d = 3.5, FIRST - timedelta(days=400)
    while d <= last:
        rate *= math.exp(float(rng.normal(0.0008, 0.006)))
        if d.weekday() < 5:
            fx[d] = rate
        d += timedelta(days=1)
    cpi = {
        date(y, m, 1): 100 * 1.02 ** ((y - 2015) * 12 + m) for y in range(2015, 2027) for m in range(1, 13)
    }
    cpi = {k: v for k, v in cpi.items() if k <= last}
    supply = {
        c.code: Supply(
            production={y: 1000 + 100 * math.sin(y) for y in range(2010, last.year)},
            exports={y: 300 + 20 * math.cos(y) for y in range(2010, last.year)},
        )
        for c in cs[:2]
    }
    return Context(
        weather=weather(last=last),
        groups=groups,
        regions={"a": weather(seed=4, last=last), "b": weather(seed=5, last=last)},
        fx=fx,
        cpi=cpi,
        supply=supply,
        crops=cs,
    )
