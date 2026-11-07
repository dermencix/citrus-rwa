"""Rolling-origin evaluation with yearly expanding-window refits (ADR-0004).

Cutoffs are 31 December of CUTOFF_YEARS plus the last complete week (the live forecast). A model of
cutoff `c` is trained on rows whose target week is complete by `c`, and forecasts every origin `w`
whose latest usable cutoff is `c` (the largest `c <= w + 6 days`). So every stored forecast is one
that could have been made at its origin, in the evaluation and in the game alike.

Intervals of origin year Y are calibrated on the forecasts of origins in the CALIBRATION_WEEKS before
1 January Y whose target was already known then. Model choice (ridge alpha, the selected family per
horizon, see `select_family`) looks at the validation period only; test and holdout are reported,
never tuned on. The same holds for feature groups (`citrus ml ablation`).
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np

from citrus.ml import conformal, metrics
from citrus.ml.features import (
    HORIZONS,
    Context,
    CropWeeks,
    Profile,
    build_frame,
    complete_by,
    target_week,
    training_origins,
)
from citrus.ml.models import (
    CATBOOST_PARAMS,
    COMBO_PARTS,
    MEDIAN,
    NAIVE_FAMILIES,
    QUANTILES,
    RIDGE_ALPHAS,
    candidates,
    family_of,
)

CUTOFF_YEARS = tuple(range(2019, 2026))
PERIODS: dict[str, tuple[int, int]] = {
    "warmup": (2020, 2020),
    "validation": (2021, 2022),
    "test": (2023, 2025),
    "holdout": (2026, 2026),
}
SELECTION_PERIOD = "validation"
CALIBRATION_WEEKS = 104
MIN_TRAIN_ROWS = 50
ALL_CROPS = "ALL"
RAW_SUFFIX = "_raw"  # metrics of a quantile model's own (uncalibrated) intervals


@dataclass(frozen=True, slots=True)
class Forecast:
    crop: str
    origin: date
    horizon: int
    family: str
    cutoff: date
    origin_price: float  # base-month TL/kg
    q: tuple[float, ...]  # log ratio quantiles (QUANTILES), calibrated
    actual: float | None  # realized log ratio, if the target week is in the data


@dataclass(frozen=True, slots=True)
class MetricRow:
    family: str
    horizon: int
    period: str  # a PERIODS name or a single origin year ("2025")
    crop: str  # crop code or ALL_CROPS
    n: int
    mae: float
    mape: float
    skill: float | None  # 1 - MAE / MAE(naive_last) on the same rows
    coverage80: float
    coverage90: float
    width80: float
    pinball: float


@dataclass
class Evaluation:
    data_hash: str
    config: dict[str, Any]
    metrics: list[MetricRow] = field(default_factory=list)
    selected: dict[int, str] = field(default_factory=dict)
    forecasts: list[Forecast] = field(default_factory=list)


def cutoffs(crops: Sequence[CropWeeks]) -> list[date]:
    yearly = [date(y, 12, 31) for y in CUTOFF_YEARS]
    last = max(complete_by(w) for c in crops for w in c.price)
    return yearly + ([last] if last > yearly[-1] else [])


def cutoff_for(origin: date, cuts: Sequence[date]) -> date | None:
    """The latest cutoff whose training data is all known once the origin week is complete."""
    usable = [c for c in cuts if c <= complete_by(origin)]
    return max(usable) if usable else None


@dataclass(slots=True)
class _Raw:
    """Raw predictions of one (candidate, horizon) over all origins, in a fixed row order."""

    crop: list[str] = field(default_factory=list)
    origin: list[date] = field(default_factory=list)
    cutoff: list[date] = field(default_factory=list)
    price: list[float] = field(default_factory=list)
    q: list[np.ndarray] = field(default_factory=list)
    y: list[float] = field(default_factory=list)

    def arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        q = np.vstack(self.q) if self.q else np.zeros((0, len(QUANTILES)))
        return np.array(self.price, dtype=float), q, np.array(self.y, dtype=float)


def _period_of(year: int) -> str | None:
    for name, (lo, hi) in PERIODS.items():
        if lo <= year <= hi:
            return name
    return None


def _calibrated(raw: _Raw, horizon: int, quantile_model: bool) -> np.ndarray:
    _, q, y = raw.arrays()
    out = q.copy()
    years = np.array([o.year for o in raw.origin])
    targets = [complete_by(target_week(o, horizon)) for o in raw.origin]
    for year in sorted(set(years.tolist())):
        start = date(year, 1, 1)
        window = start - timedelta(weeks=CALIBRATION_WEEKS)
        cal = np.array(
            [
                window <= o < start and t < start and not np.isnan(v)
                for o, t, v in zip(raw.origin, targets, y, strict=True)
            ],
            dtype=bool,
        )
        rows = years == year
        if quantile_model:
            out[rows] = conformal.calibrate_quantile(q[rows], q[cal], y[cal])
        else:
            out[rows] = conformal.calibrate_point(q[rows], y[cal] - q[cal][:, MEDIAN])
    return out


def _metric_rows(
    family: str,
    horizon: int,
    raw: _Raw,
    q: np.ndarray,
    naive_mae: dict[tuple[str, str], float],
) -> list[MetricRow]:
    price, _, y = raw.arrays()
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, (crop, origin) in enumerate(zip(raw.crop, raw.origin, strict=True)):
        names = [str(origin.year)]
        if (p := _period_of(origin.year)) is not None:
            names.append(p)
        for name in names:
            groups[(name, crop)].append(i)
            groups[(name, ALL_CROPS)].append(i)
    out: list[MetricRow] = []
    for (period, crop), idx in sorted(groups.items()):
        ix = np.array(idx)
        s = metrics.score(price[ix], y[ix], q[ix])
        if s is None:
            continue
        base = naive_mae.get((period, crop))
        out.append(
            MetricRow(
                family=family,
                horizon=horizon,
                period=period,
                crop=crop,
                n=s.n,
                mae=s.mae,
                mape=s.mape,
                skill=(1 - s.mae / base) if base else None,
                coverage80=s.coverage80,
                coverage90=s.coverage90,
                width80=s.width80,
                pinball=s.pinball,
            )
        )
    return out


QUANTILE_FAMILIES = ("catboost", "catboost_resid")
# Robust selection rule, fixed before looking at test/holdout: a single learned model replaces the
# combination only if it beats it on validation MAE by more than this margin.
COMBO_MARGIN = 0.02


def select_family(validation_mae: dict[str, float]) -> str:
    """Lowest validation MAE wins, except that a single learned model (not naive) must beat `combo`
    by more than COMBO_MARGIN; otherwise the less fragile combination is used."""
    best = min(validation_mae, key=lambda f: (validation_mae[f], f))
    combo = validation_mae.get("combo")
    if combo is None or best in NAIVE_FAMILIES or best == "combo":
        return best
    return best if validation_mae[best] < (1 - COMBO_MARGIN) * combo else "combo"


def _combo(raw: dict[tuple[str, int], _Raw], h: int) -> _Raw | None:
    """Equal-weight mean of the parts' medians, as a point forecast (rows are in the same order)."""
    parts = [raw.get((name, h)) for name in COMBO_PARTS]
    if any(p is None for p in parts):
        return None
    first = parts[0]
    assert first is not None
    medians = np.mean([np.vstack(p.q)[:, MEDIAN] for p in parts if p is not None], axis=0)
    return _Raw(
        crop=list(first.crop),
        origin=list(first.origin),
        cutoff=list(first.cutoff),
        price=list(first.price),
        q=list(np.repeat(medians.reshape(-1, 1), len(QUANTILES), axis=1)),
        y=list(first.y),
    )


def run(
    crops: Sequence[CropWeeks],
    ctx: Context,
    *,
    data_hash: str,
    seed: int = 0,
    catboost_params: dict[str, Any] | None = None,
    horizons: Sequence[int] = HORIZONS,
    families: Sequence[str] | None = None,
) -> Evaluation:
    """Fit every candidate at every cutoff, calibrate, score and pick one family per horizon.

    `ctx.groups` selects the feature groups; `families` restricts the model families (for ablations).
    """
    cuts = cutoffs(crops)
    assigned: dict[date, dict[str, list[date]]] = defaultdict(lambda: defaultdict(list))
    for c in crops:
        for w in c.origins:
            cut = cutoff_for(w, cuts)
            if cut is not None:
                assigned[cut][c.code].append(w)
    fits = candidates(seed, catboost_params, families)
    raw: dict[tuple[str, int], _Raw] = defaultdict(_Raw)
    train_rows: dict[str, dict[int, int]] = {}
    for cut in cuts:
        if cut not in assigned:
            continue
        profile = Profile.build(crops, cut)
        for h in horizons:
            train = build_frame(crops, h, profile, ctx, training_origins(crops, h, cut))
            train_rows.setdefault(cut.isoformat(), {})[h] = len(train)
            if len(train) < MIN_TRAIN_ROWS:
                continue
            pred = build_frame(crops, h, profile, ctx, assigned[cut])
            for name, fit in fits.items():
                q = fit(train).predict(pred)
                r = raw[(name, h)]
                r.crop += pred.crop
                r.origin += pred.origin
                r.cutoff += [cut] * len(pred)
                r.price += pred.origin_price.tolist()
                r.q += list(q)
                r.y += pred.y.tolist()
    if families is None or "combo" in families:
        for h in horizons:
            combo = _combo(raw, h)
            if combo is not None:
                raw[("combo", h)] = combo
    names = list(dict.fromkeys(name for name, _ in raw))

    calibrated = {
        key: _calibrated(r, key[1], family_of(key[0]) in QUANTILE_FAMILIES) for key, r in raw.items()
    }

    # Naive "last week" MAE per (period, crop) and horizon: the skill baseline.
    naive_mae: dict[int, dict[tuple[str, str], float]] = {}
    for h in horizons:
        if ("naive_last", h) in raw:
            rows = _metric_rows("naive_last", h, raw[("naive_last", h)], calibrated[("naive_last", h)], {})
            naive_mae[h] = {(m.period, m.crop): m.mae for m in rows}

    ev = Evaluation(data_hash=data_hash, config={})
    variant: dict[str, dict[str, str]] = defaultdict(dict)  # family -> horizon -> chosen variant
    for h in horizons:
        rows_by_candidate = {
            name: _metric_rows(name, h, raw[(name, h)], calibrated[(name, h)], naive_mae.get(h, {}))
            for name in names
            if (name, h) in raw
        }

        def validation_mae(
            name: str, rows_by_candidate: dict[str, list[MetricRow]] = rows_by_candidate
        ) -> float:
            for m in rows_by_candidate[name]:
                if m.period == SELECTION_PERIOD and m.crop == ALL_CROPS:
                    return m.mae
            return float("inf")

        # One variant per family (e.g. ridge alpha), chosen on the validation period.
        by_family: dict[str, list[str]] = defaultdict(list)
        for name in rows_by_candidate:
            by_family[family_of(name)].append(name)
        kept = [min(group, key=lambda n: (validation_mae(n), n)) for group in by_family.values()]
        for name in kept:
            family = family_of(name)
            if "@" in name:
                variant[family][str(h)] = name.split("@", 1)[1]
            ev.metrics += [_rename(m, family) for m in rows_by_candidate[name]]
            r, q = raw[(name, h)], calibrated[(name, h)]
            ev.forecasts += [
                Forecast(
                    crop=r.crop[i],
                    origin=r.origin[i],
                    horizon=h,
                    family=family,
                    cutoff=r.cutoff[i],
                    origin_price=r.price[i],
                    q=tuple(float(v) for v in q[i]),
                    actual=None if np.isnan(r.y[i]) else float(r.y[i]),
                )
                for i in range(len(r.crop))
            ]
            if family in QUANTILE_FAMILIES:
                _, q_raw, _ = r.arrays()
                ev.metrics += [
                    _rename(m, family + RAW_SUFFIX)
                    for m in _metric_rows(name, h, r, q_raw, naive_mae.get(h, {}))
                ]
        if kept:
            ev.selected[h] = select_family({family_of(n): validation_mae(n) for n in kept})

    ev.config = {
        "horizons": list(horizons),
        "quantiles": list(QUANTILES),
        "groups": list(ctx.groups),
        "features": list(ctx.names),
        "families": sorted({family_of(n) for n in names}),
        "cutoffs": [c.isoformat() for c in cuts],
        "periods": {k: list(v) for k, v in PERIODS.items()},
        "selection_period": SELECTION_PERIOD,
        "calibration_weeks": CALIBRATION_WEEKS,
        "ridge_alphas": list(RIDGE_ALPHAS),
        "variants": {k: dict(v) for k, v in variant.items()},
        "combo_parts": list(COMBO_PARTS),
        "combo_margin": COMBO_MARGIN,
        "catboost": {**CATBOOST_PARAMS, **(catboost_params or {})},
        "seed": seed,
        "train_rows": train_rows,
        "crops": [c.code for c in crops],
    }
    return ev


def _rename(m: MetricRow, family: str) -> MetricRow:
    return MetricRow(**{**asdict(m), "family": family})
