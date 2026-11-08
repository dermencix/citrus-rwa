"""The harvest recommendation shown in the decision panel (M6.4, ADR-0007).

From one season's scenario set (M6.3, as of the season's opening) this precomputes everything the
browser needs, so the API only reads: per window day the expected revenue, the worst-tail means,
the loss chance and the parts that explain it (price, fruit left, quality, rain); and the optimal
split for every lambda of the grid. The slider snaps to the grid; nothing is solved in the browser.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from citrus.plan import cvar
from citrus.plan.scenarios import ScenarioSet

MODEL_VERSION = "plan-v1"
MIN_SHARE = 0.001  # shares below this are dropped from a stored split


@dataclass(frozen=True)
class DayRow:
    index: int  # window day index
    mean: float  # E[R(t)], SIM per expected kg
    tail90: float
    tail95: float
    p_loss: float  # P(more than 10% of the fruit lost)
    price_b: float  # E[grade-B price], SIM per kg
    survival: float  # E[share of the fruit left at the actual pick]
    quality: float  # E[grade price factor relative to B at the actual pick]
    p_rain: float  # P(rain moves the pick to a later day)


@dataclass(frozen=True)
class SplitRow:
    lam: float
    shares: list[tuple[int, float]]  # (window day index, share), shares >= MIN_SHARE, sum 1
    mean: float
    tail: float


@dataclass(frozen=True)
class Recommendation:
    days: list[DayRow]
    splits: list[SplitRow]
    alpha: float
    scenarios: int
    weather_years: tuple[int, ...]
    price_years: tuple[int, ...]
    digest: str


def _shares(x: np.ndarray) -> list[tuple[int, float]]:
    keep = [(int(i), float(x[i])) for i in np.flatnonzero(x >= MIN_SHARE)]
    total = sum(s for _, s in keep)
    return [(i, round(s / total, 6)) for i, s in keep]


def recommend(
    sset: ScenarioSet, *, alpha: float = 0.9, lambdas: Sequence[float] = cvar.LAMBDAS
) -> Recommendation:
    stats = cvar.day_stats(sset.r, sset.w, sset.survival)
    weather = sset.weather
    m = sset.r.shape[1]
    survival = weather.survival.mean(axis=0)
    quality = (weather.grades @ sset.grade_factors).mean(axis=0)
    p_rain = (weather.moved != np.arange(m)[None, :]).mean(axis=0)
    price_b = sset.prices.b_price.mean(axis=0)
    days = [
        DayRow(
            index=s.index,
            mean=s.mean,
            tail90=s.tail90,
            tail95=s.tail95,
            p_loss=s.p_loss,
            price_b=float(price_b[s.index]),
            survival=float(survival[s.index]),
            quality=float(quality[s.index]),
            p_rain=float(p_rain[s.index]),
        )
        for s in stats
    ]
    splits = []
    for split in cvar.frontier(sset.r, sset.w, alpha=alpha, lambdas=lambdas):
        splits.append(SplitRow(lam=split.lam, shares=_shares(split.x), mean=split.mean, tail=split.tail))
    return Recommendation(
        days=days,
        splits=splits,
        alpha=alpha,
        scenarios=int(sset.r.shape[0]),
        weather_years=sset.weather_years,
        price_years=sset.price_years,
        digest=sset.digest,
    )


def lam_key(lam: float) -> str:
    """JSON key of a lambda: "0", "0.25", "0.5", "1", "2"."""
    return f"{lam:g}"
