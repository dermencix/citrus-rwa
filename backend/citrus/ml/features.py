"""As-of features for the weekly price forecast.

The forecast origin is an in-season week `w` (dated by its Monday). Week `w` is complete, and its
price known, from Monday `w + 7` on (hal.gov.tr bulletins carry the previous day's trades). Every
feature of origin `w` only uses weeks `<= w`, weather days `<= w` (its Monday, a conservative margin
for the weather archive's lag) and the seasonal profile of the model's cutoff, which only uses
weeks complete by that cutoff. `tests/ml/test_features.py` checks this by perturbing later data.

The target of horizon `h` is `log(p[w + h weeks] / p[w])`; it is NaN when that week is not in season.

Features come in groups (`GROUPS`): `base` (the crop's own series, seasonality, orchard weather) is
always on; `region` (weather of the main producing areas), `fx` (USD/TRY), `supply` (USDA PSD crop
size, approximately as-of: see ADR-0004) and `market` (other crops, total Hal volume, trade days)
are optional so their value can be measured one by one (`citrus ml ablation`).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from citrus.data.series import WeekPoint

HORIZONS = (1, 4, 8)
RETURN_LAGS = (1, 2, 4, 8, 52)
WEATHER_DAYS = 28
PROFILE_SMOOTH_WEEKS = 2
WEEK = timedelta(days=7)

BASE_FEATURES: tuple[str, ...] = (
    *(f"ret_{k}" for k in RETURN_LAGS),
    "woy_sin",
    "woy_cos",
    "season_run",
    "season_density",
    "profile_delta",
    "last_year_delta",
    "volume_ret_1",
    "volume_ret_52",
    "frost_days_28",
    "rain_mm_28",
    "tmin_28",
)
GROUPS: dict[str, tuple[str, ...]] = {
    "base": BASE_FEATURES,
    "region": ("reg_frost_28", "reg_tmin_28", "reg_rain_28", "reg_heat_28", "reg_frost_season"),
    "fx": ("fx_ret_4", "fx_ret_13", "fx_real_52"),
    "supply": ("sup_prod_anom", "sup_prod_yoy", "sup_export_share", "sup_current"),
    "market": ("mkt_other_ret_4", "mkt_volume_yoy", "trade_days"),
}
ALL_GROUPS = tuple(GROUPS)
# Groups `citrus ml run` uses unless told otherwise; chosen on the validation period of `citrus ml
# ablation` (ADR-0004).
DEFAULT_GROUPS: tuple[str, ...] = ("base", "region")
FEATURE_NAMES = BASE_FEATURES  # base columns come first in every frame, so COL is valid for all
COL = {name: i for i, name in enumerate(BASE_FEATURES)}
SUPPLY_AVAILABLE = (1, 1)  # (month, day) of year Y+1 from which marketing year Y's estimate is used


def feature_names(groups: Sequence[str]) -> tuple[str, ...]:
    return tuple(n for g in ALL_GROUPS if g == "base" or g in groups for n in GROUPS[g])


# day -> (tmax, tmin, precipitation); any may be missing
Weather = Mapping[date, tuple[float | None, float | None, float | None]]


@dataclass(frozen=True, slots=True)
class Supply:
    """One commodity's annual supply in 1000 t: marketing year -> value."""

    production: dict[int, float] = field(default_factory=dict)
    exports: dict[int, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CropWeeks:
    """One crop's weekly series: in-season real prices and every week's volume."""

    code: str
    price: dict[date, float]  # in-season weeks only, base-month TL/kg
    volume: dict[date, float]  # all weeks with trades, kg
    days: dict[date, int] = field(default_factory=dict)  # trade days per week

    @staticmethod
    def from_points(code: str, points: Sequence[WeekPoint]) -> CropWeeks:
        return CropWeeks(
            code=code,
            price={p.week: float(p.real) for p in points if p.in_season and p.real > 0},
            volume={p.week: float(p.volume_kg) for p in points if p.volume_kg > 0},
            days={p.week: p.days for p in points},
        )

    @property
    def origins(self) -> list[date]:
        return sorted(self.price)


@dataclass(frozen=True, slots=True)
class Context:
    """Everything besides the crop's own series that features may read (each only as of the origin)."""

    weather: Weather  # the orchard's location (base group)
    groups: tuple[str, ...] = ("base",)
    regions: Mapping[str, Weather] = field(default_factory=dict)
    fx: Mapping[date, float] = field(default_factory=dict)  # business day -> USD/TRY
    cpi: Mapping[date, float] = field(default_factory=dict)  # month (1st) -> index
    supply: Mapping[str, Supply] = field(default_factory=dict)  # crop code -> its commodity's supply
    crops: Sequence[CropWeeks] = ()  # every crop, for the market group

    def with_groups(self, groups: Sequence[str]) -> Context:
        unknown = set(groups) - set(ALL_GROUPS)
        if unknown:
            raise ValueError(f"unknown feature group(s): {', '.join(sorted(unknown))}")
        return Context(
            weather=self.weather,
            groups=tuple(g for g in ALL_GROUPS if g == "base" or g in groups),
            regions=self.regions,
            fx=self.fx,
            cpi=self.cpi,
            supply=self.supply,
            crops=self.crops,
        )

    @property
    def names(self) -> tuple[str, ...]:
        return feature_names(self.groups)


def complete_by(week: date) -> date:
    """The last day of `week`: its price is known the day after."""
    return week + timedelta(days=6)


def week_of_year(d: date) -> int:
    """ISO week, with week 53 folded into 52 so every year has the same buckets."""
    return min(52, d.isocalendar().week)


def marketing_year(d: date) -> int:
    """1 Sep - 31 Aug, named by the year it starts in (as in the simulation)."""
    return d.year if d.month >= 9 else d.year - 1


@dataclass(frozen=True, slots=True)
class Profile:
    """Mean seasonal shape of log price per crop and week of year, from weeks complete by `cutoff`.

    Each marketing year is demeaned first, so the profile is a shape (relative level), not a level:
    inflation and supply shocks between years do not leak into the seasonal curve.
    """

    cutoff: date
    shape: dict[str, dict[int, float]] = field(default_factory=dict)

    @staticmethod
    def build(crops: Sequence[CropWeeks], cutoff: date) -> Profile:
        shape: dict[str, dict[int, float]] = {}
        for c in crops:
            by_year: dict[int, list[tuple[date, float]]] = {}
            for w, p in c.price.items():
                if complete_by(w) <= cutoff:
                    by_year.setdefault(marketing_year(w), []).append((w, math.log(p)))
            sums: dict[int, list[float]] = {}
            for rows in by_year.values():
                if len(rows) < 4:  # too few weeks to demean meaningfully
                    continue
                mean = sum(v for _, v in rows) / len(rows)
                for w, v in rows:
                    sums.setdefault(week_of_year(w), []).append(v - mean)
            raw = {k: sum(v) / len(v) for k, v in sums.items()}
            smooth: dict[int, float] = {}
            for k in range(1, 53):
                near = [
                    raw[(k - 1 + d) % 52 + 1]
                    for d in range(-PROFILE_SMOOTH_WEEKS, PROFILE_SMOOTH_WEEKS + 1)
                    if (k - 1 + d) % 52 + 1 in raw
                ]
                if k in raw and near:
                    smooth[k] = sum(near) / len(near)
            shape[c.code] = smooth
        return Profile(cutoff=cutoff, shape=shape)

    def delta(self, code: str, origin: date, target: date) -> float:
        s = self.shape.get(code, {})
        a, b = s.get(week_of_year(origin)), s.get(week_of_year(target))
        return math.nan if a is None or b is None else b - a


def _log_ratio(a: float | None, b: float | None) -> float:
    return math.nan if a is None or b is None or a <= 0 or b <= 0 else math.log(a / b)


def _near_known(series: Mapping[date, float], week: date, origin: date) -> float | None:
    """Value at `week`, else one week earlier, else one week later; never after `origin`."""
    for shift in (0, -1, 1):
        w = week + shift * WEEK
        if w <= origin and (v := series.get(w)) is not None:
            return v
    return None


def _weather_window(
    weather: Weather, origin: date, days: int
) -> list[tuple[float | None, float | None, float | None]]:
    return [x for i in range(days) if (x := weather.get(origin - timedelta(days=i))) is not None]


def _mean(v: list[float]) -> float:
    return sum(v) / len(v) if v else math.nan


def _region_features(ctx: Context, origin: date) -> list[float]:
    """Producing areas' last 28 days (frost days, lowest Tmin, rain, hot days) and frost days since
    1 October, averaged over the areas (lowest Tmin: the minimum)."""
    if not ctx.regions:
        return [math.nan] * len(GROUPS["region"])
    season_start = date(origin.year if origin.month >= 10 else origin.year - 1, 10, 1)
    frost: list[float] = []
    tmin: list[float] = []
    rain: list[float] = []
    heat: list[float] = []
    frost_season: list[float] = []
    for w in ctx.regions.values():
        recent = _weather_window(w, origin, WEATHER_DAYS)
        tmins = [t for _, t, _ in recent if t is not None]
        tmaxs = [t for t, _, _ in recent if t is not None]
        rains = [r for _, _, r in recent if r is not None]
        if tmins:
            frost.append(float(sum(1 for t in tmins if t < 0)))
            tmin.append(min(tmins))
        if rains:
            rain.append(float(sum(rains)))
        if tmaxs:
            heat.append(float(sum(1 for t in tmaxs if t >= 35)))
        season = _weather_window(w, origin, (origin - season_start).days + 1)
        if season:
            frost_season.append(float(sum(1 for _, t, _ in season if t is not None and t < 0)))
    return [_mean(frost), min(tmin) if tmin else math.nan, _mean(rain), _mean(heat), _mean(frost_season)]


def _fx_on(fx: Mapping[date, float], d: date) -> float | None:
    """The last rate published on or before `d` (looks back up to 10 days over holidays)."""
    for i in range(11):
        v = fx.get(d - timedelta(days=i))
        if v is not None:
            return v
    return None


def _month(d: date, back: int) -> date:
    m = d.year * 12 + d.month - 1 - back
    return date(m // 12, m % 12 + 1, 1)


def _fx_features(ctx: Context, origin: date) -> list[float]:
    """USD/TRY change over 4, 13 and 52 weeks; the 52-week one net of CPI inflation (real change)."""
    now = _fx_on(ctx.fx, origin)
    ret4 = _log_ratio(now, _fx_on(ctx.fx, origin - timedelta(days=28)))
    ret13 = _log_ratio(now, _fx_on(ctx.fx, origin - timedelta(days=91)))
    ret52 = _log_ratio(now, _fx_on(ctx.fx, origin - timedelta(days=364)))
    # CPI of month m is published early in m+1: the month two before the origin's is always known.
    infl = _log_ratio(ctx.cpi.get(_month(origin, 2)), ctx.cpi.get(_month(origin, 14)))
    return [ret4, ret13, ret52 - infl]


def _supply_features(ctx: Context, code: str, origin: date) -> list[float]:
    """Latest marketing year usable at the origin: production vs the 3 years before and vs last year,
    export share, and whether that year is the current Turkish citrus season (Oct-Sep)."""
    s = ctx.supply.get(code)
    if s is None or not s.production:
        return [math.nan] * len(GROUPS["supply"])
    month, day = SUPPLY_AVAILABLE
    known = [y for y in s.production if date(y + 1, month, day) <= origin]
    if not known:
        return [math.nan] * len(GROUPS["supply"])
    y = max(known)
    prod = s.production[y]
    prev = [s.production[k] for k in (y - 1, y - 2, y - 3) if k in s.production]
    exports = s.exports.get(y)
    season = origin.year if origin.month >= 10 else origin.year - 1
    return [
        _log_ratio(prod, sum(prev) / len(prev)) if prev else math.nan,
        _log_ratio(prod, s.production.get(y - 1)),
        exports / prod if exports is not None and prod > 0 else math.nan,
        1.0 if y == season else 0.0,
    ]


def _market_features(ctx: Context, c: CropWeeks, origin: date) -> list[float]:
    """Other crops' mean 4-week log return, total Hal volume vs a year ago, trade days this week."""
    others = [
        r
        for o in ctx.crops
        if o.code != c.code
        and not math.isnan(r := _log_ratio(o.price.get(origin), o.price.get(origin - 4 * WEEK)))
    ]
    now = sum(o.volume.get(origin, 0.0) for o in ctx.crops)
    year_ago = sum(o.volume.get(origin - 52 * WEEK, 0.0) for o in ctx.crops)
    days = c.days.get(origin)
    return [
        _mean(others),
        _log_ratio(now or None, year_ago or None),
        float(days) if days is not None else math.nan,
    ]


def origin_features(c: CropWeeks, origin: date, horizon: int, profile: Profile, ctx: Context) -> list[float]:
    """The feature vector of one (crop, origin, horizon) row; only data known at `origin`."""
    weather = ctx.weather
    p0 = c.price[origin]
    target = origin + horizon * WEEK
    row: list[float] = [_log_ratio(p0, c.price.get(origin - k * WEEK)) for k in RETURN_LAGS]
    angle = 2 * math.pi * (week_of_year(origin) - 1) / 52
    run = 0
    while run < 52 and origin - (run + 1) * WEEK in c.price:
        run += 1
    density = sum(1 for k in range(1, 5) if origin - k * WEEK in c.price)
    # Same week last year, relative to now (target - 52 weeks is before the origin for h <= 8).
    last_year = _near_known(c.price, target - 52 * WEEK, origin)
    days = [origin - timedelta(days=i) for i in range(WEATHER_DAYS)]
    tmins = [t for d in days if (x := weather.get(d)) is not None and (t := x[1]) is not None]
    rain = [r for d in days if (x := weather.get(d)) is not None and (r := x[2]) is not None]
    row += [
        math.sin(angle),
        math.cos(angle),
        float(run),
        float(density),
        profile.delta(c.code, origin, target),
        _log_ratio(last_year, p0),
        _log_ratio(c.volume.get(origin), c.volume.get(origin - WEEK)),
        _log_ratio(c.volume.get(origin), c.volume.get(origin - 52 * WEEK)),
        float(sum(1 for t in tmins if t < 0)) if tmins else math.nan,
        float(sum(rain)) if rain else math.nan,
        min(tmins) if tmins else math.nan,
    ]
    if "region" in ctx.groups:
        row += _region_features(ctx, origin)
    if "fx" in ctx.groups:
        row += _fx_features(ctx, origin)
    if "supply" in ctx.groups:
        row += _supply_features(ctx, c.code, origin)
    if "market" in ctx.groups:
        row += _market_features(ctx, c, origin)
    return row


@dataclass(slots=True)
class Frame:
    """Rows of one horizon: features `X` (NaN = missing), target `y` (NaN = unknown) and row keys."""

    horizon: int
    crop: list[str]
    origin: list[date]
    origin_price: np.ndarray
    X: np.ndarray
    y: np.ndarray

    def __len__(self) -> int:
        return len(self.crop)

    def take(self, mask: np.ndarray) -> Frame:
        idx = np.flatnonzero(mask)
        return Frame(
            horizon=self.horizon,
            crop=[self.crop[i] for i in idx],
            origin=[self.origin[i] for i in idx],
            origin_price=self.origin_price[idx],
            X=self.X[idx],
            y=self.y[idx],
        )


def target_week(origin: date, horizon: int) -> date:
    return origin + horizon * WEEK


def build_frame(
    crops: Sequence[CropWeeks],
    horizon: int,
    profile: Profile,
    ctx: Context,
    origins: Mapping[str, Sequence[date]],
) -> Frame:
    """Rows for the given origins of each crop (crop code -> origin weeks, all in season)."""
    crop: list[str] = []
    origin: list[date] = []
    price: list[float] = []
    xs: list[list[float]] = []
    ys: list[float] = []
    for c in crops:
        for w in origins.get(c.code, ()):
            crop.append(c.code)
            origin.append(w)
            price.append(c.price[w])
            xs.append(origin_features(c, w, horizon, profile, ctx))
            ys.append(_log_ratio(c.price.get(target_week(w, horizon)), c.price[w]))
    return Frame(
        horizon=horizon,
        crop=crop,
        origin=origin,
        origin_price=np.array(price, dtype=float),
        X=np.array(xs, dtype=float).reshape(len(xs), len(ctx.names)),
        y=np.array(ys, dtype=float),
    )


def training_origins(crops: Sequence[CropWeeks], horizon: int, cutoff: date) -> dict[str, list[date]]:
    """Origins whose target week is in season and complete by `cutoff` (so the label is known)."""
    return {
        c.code: [
            w
            for w in c.origins
            if target_week(w, horizon) in c.price and complete_by(target_week(w, horizon)) <= cutoff
        ]
        for c in crops
    }
