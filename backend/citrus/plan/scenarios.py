"""Scenarios for one harvest decision, built from real history as of the decision date (ADR-0006).

A scenario is a pair (weather year w, price year p):
- weather: the M6.2 rules on the hourly weather of marketing year w (1990 .. Y-1), giving what is
  left on each window day, its grade mix and whether the day is harvestable;
- price: the real weekly price path of marketing year p, a year whose window ended before the
  decision, scaled by the level ratio of the 4 weeks before the decision (Y over p, clipped).
The pairs are the full cross product with equal weights: weather and price are assumed independent
(the M6.2 check found no link between local weather and national production). Nothing is drawn at
random; the empirical distribution is enumerated.

`r[s, t]` is the revenue of 1 kg of expected harvest assigned to window day t: rain on t moves the
pick to the next harvestable day (as the simulation's producer does), or, with no dry day left,
it is picked wet on the last day. Units: SIM per kg (1 SIM = 1 real TL), floats.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import numpy as np

from citrus.data.series import WeekPoint, monday
from citrus.risk import calendar, rules
from citrus.risk.params import RiskParams
from citrus.risk.weather import Archive

LEVEL_WEEKS = 4  # weeks before the decision that set the price level
LEVEL_CLIP = (0.5, 2.0)
MIN_PRICE_COVERAGE = 0.5  # share of window weeks a price year needs to count
WET_HARVEST_DOWNGRADE = 0.1  # same as the simulation (simulation.harvest_risk)


class ScenarioDataError(ValueError):
    """Not enough history for a decision."""


@dataclass(frozen=True)
class Decision:
    """One season's decision on the real calendar. Offsets are days from 1 September of `year`."""

    year: int  # the real marketing year played
    window: tuple[int, int]  # window offsets (first, last), inclusive
    as_of: date  # decision date; only data known before it is used

    @property
    def days(self) -> int:
        return self.window[1] - self.window[0] + 1

    def dates(self, year: int | None = None) -> list[date]:
        y = self.year if year is None else year
        return calendar.season_days(y, self.window[0], self.window[1])


@dataclass(frozen=True)
class WeatherPaths:
    years: tuple[int, ...]
    survival: np.ndarray  # (W, m) at the day the fruit is actually picked (after rain moves)
    grades: np.ndarray  # (W, m, 3)
    moved: np.ndarray  # (W, m) int, the window index of the actual pick


@dataclass(frozen=True)
class PricePaths:
    years: tuple[int, ...]
    b_price: np.ndarray  # (P, m) grade-B SIM per kg on each window day, level-scaled
    ratios: tuple[float, ...]


@dataclass(frozen=True)
class ScenarioSet:
    r: np.ndarray  # (S, m) SIM per expected kg
    w: np.ndarray  # (S,)
    survival: np.ndarray  # (S, m)
    weather_years: tuple[int, ...]
    price_years: tuple[int, ...]
    ratios: tuple[float, ...]
    digest: str  # hash of the inputs that shaped `r`
    weather: WeatherPaths  # the axes behind `r` (M6.4 explains a recommendation with them)
    prices: PricePaths
    grade_factors: np.ndarray  # (3,) grade price relative to B


def pick_index(harvestable: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(Y, m) -> (index of the first harvestable day >= t, or m-1; wet flag where none is left)."""
    y, m = harvestable.shape
    nxt = np.full((y, m), m - 1, dtype=np.int64)
    wet = np.zeros((y, m), dtype=bool)
    for k in range(y):
        upcoming = -1
        for t in range(m - 1, -1, -1):
            if harvestable[k, t]:
                upcoming = t
            if upcoming >= 0:
                nxt[k, t] = upcoming
            else:
                wet[k, t] = True
    return nxt, wet


def _downgrade(g: np.ndarray, d: float) -> np.ndarray:
    a, b, c = g[..., 0], g[..., 1], g[..., 2]
    return np.stack([a * (1 - d), b * (1 - d) + a * d, c + b * d], axis=-1)


def picked(path: rules.Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Survival and grades on the day a pick assigned to t actually happens, and that day's index."""
    nxt, wet = pick_index(path.harvestable)
    rows = np.arange(nxt.shape[0])[:, None]
    survival = path.survival[rows, nxt]
    grades = path.grades[rows, nxt]
    grades = np.where(wet[..., None], _downgrade(grades, WET_HARVEST_DOWNGRADE), grades)
    return survival, grades, nxt


def weather_paths(
    archive: Archive,
    p: RiskParams,
    decision: Decision,
    base_grades: Sequence[float],
    rain_block_mm: float,
    years: Sequence[int] | None = None,
) -> WeatherPaths:
    """The rules over the reference years (default: 1990 .. year-1, complete years only)."""
    ref = calendar.reference_years(decision.year) if years is None else list(years)
    first = calendar.first_offset(p, decision.window)
    temps, rain, used = calendar.stack(archive, ref, first, decision.window[1])
    if not used:
        raise ScenarioDataError(f"no complete weather year before {decision.year}")
    path = rules.path(p, temps, rain, decision.window[0] - first, np.asarray(base_grades), rain_block_mm)
    survival, grades, moved = picked(path)
    return WeatherPaths(years=used, survival=survival, grades=grades, moved=moved)


def realized_weather(
    archive: Archive, p: RiskParams, decision: Decision, base_grades: Sequence[float], rain_block_mm: float
) -> WeatherPaths:
    """The played year's own weather (backtest only: known after the season)."""
    return weather_paths(archive, p, decision, base_grades, rain_block_mm, years=[decision.year])


def _in_season(points: Sequence[WeekPoint]) -> dict[date, Decimal]:
    return {pt.week: pt.real for pt in points if pt.in_season}


def _known(prices: dict[date, Decimal], as_of: date) -> dict[date, Decimal]:
    """Weeks complete before the decision date (a week is known once its Sunday has passed)."""
    return {w: v for w, v in prices.items() if w + timedelta(days=7) <= as_of}


def _level(prices: dict[date, Decimal], before: date) -> float | None:
    """Mean real price of the in-season weeks that end in the LEVEL_WEEKS weeks before `before`."""
    lo = before - timedelta(weeks=LEVEL_WEEKS)
    vals = [float(v) for w, v in prices.items() if lo <= w and w + timedelta(days=7) <= before]
    return sum(vals) / len(vals) if vals else None


def year_path(prices: dict[date, Decimal], dates: Sequence[date]) -> np.ndarray | None:
    """Real price per day from the weekly series: the day's week, gaps filled linearly between the
    nearest weeks of the same window (flat at the ends). None below MIN_PRICE_COVERAGE."""
    weeks = sorted({monday(d) for d in dates})
    have = [w for w in weeks if w in prices]
    if not have or len(have) < MIN_PRICE_COVERAGE * len(weeks):
        return None
    xs = np.array([(w - weeks[0]).days for w in have], dtype=float)
    ys = np.array([float(prices[w]) for w in have])
    at = np.array([(monday(d) - weeks[0]).days for d in dates], dtype=float)
    return np.interp(at, xs, ys)


def price_paths(points: Sequence[WeekPoint], decision: Decision, multiplier: float = 1.0) -> PricePaths:
    """Analog price years: complete before the decision, scaled to the decision's price level."""
    known = _known(_in_season(points), decision.as_of)
    now = _level(known, decision.as_of)
    shift = decision.as_of - date(decision.year, 9, 1)
    years, paths, ratios = [], [], []
    for p in range(decision.year - 1, 2000, -1):
        dates = decision.dates(p)
        if dates[-1] + timedelta(days=7) > decision.as_of:
            continue
        path = year_path(known, dates)
        if path is None:
            continue
        then = _level(known, date(p, 9, 1) + shift)
        ratio = 1.0 if now is None or then is None else min(LEVEL_CLIP[1], max(LEVEL_CLIP[0], now / then))
        years.append(p)
        paths.append(path * ratio * multiplier)
        ratios.append(round(ratio, 6))
    if not years:
        raise ScenarioDataError(f"no price year with a complete window before {decision.as_of}")
    order = np.argsort(years)
    return PricePaths(
        years=tuple(years[i] for i in order),
        b_price=np.stack([paths[i] for i in order]),
        ratios=tuple(ratios[i] for i in order),
    )


def realized_prices(points: Sequence[WeekPoint], decision: Decision, multiplier: float = 1.0) -> np.ndarray:
    """The played year's own prices (backtest only)."""
    path = year_path(_in_season(points), decision.dates())
    if path is None:
        raise ScenarioDataError(f"no real prices for the {decision.year} window")
    return path * multiplier


def grade_price_factors(grade_factors_bps: dict[int, int]) -> np.ndarray:
    """Grade price relative to grade B, the base of the weekly series (simulation.real.crop_prices)."""
    b = grade_factors_bps[2]
    return np.array([grade_factors_bps[g] / b for g in (1, 2, 3)])


def revenue(weather: WeatherPaths, prices: PricePaths, grade_factors: np.ndarray) -> np.ndarray:
    """(W*P, m): scenario (w, p) at row w * P + p. Price is taken on the actual pick day."""
    value = weather.survival[:, None, :] * np.einsum("wmg,g->wm", weather.grades, grade_factors)[:, None, :]
    price = prices.b_price[None, :, :]  # (1, P, m)
    price_at_pick = np.take_along_axis(
        np.broadcast_to(price, (weather.moved.shape[0], *prices.b_price.shape)),
        np.broadcast_to(weather.moved[:, None, :], (weather.moved.shape[0], *prices.b_price.shape)),
        axis=2,
    )
    r = value * price_at_pick
    return r.reshape(-1, r.shape[-1])


def build(
    archive: Archive,
    points: Sequence[WeekPoint],
    p: RiskParams,
    decision: Decision,
    *,
    base_grades: Sequence[float],
    rain_block_mm: float,
    grade_factors_bps: dict[int, int],
    multiplier: float = 1.0,
) -> ScenarioSet:
    weather = weather_paths(archive, p, decision, base_grades, rain_block_mm)
    prices = price_paths(points, decision, multiplier)
    gf = grade_price_factors(grade_factors_bps)
    r = revenue(weather, prices, gf)
    s = r.shape[0]
    survival = np.repeat(weather.survival, len(prices.years), axis=0)
    digest = hashlib.sha256(
        json.dumps(
            {
                "decision": [decision.year, list(decision.window), decision.as_of.isoformat()],
                "weather_years": list(weather.years),
                "price_years": list(prices.years),
                "ratios": list(prices.ratios),
                "r": np.round(r, 6).tolist(),
            },
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return ScenarioSet(
        r=r,
        w=np.full(s, 1.0 / s),
        survival=survival,
        weather_years=weather.years,
        price_years=prices.years,
        ratios=prices.ratios,
        digest=digest,
        weather=weather,
        prices=prices,
        grade_factors=gf,
    )
