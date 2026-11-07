"""Forecast families. Each fitted model predicts raw quantiles of the log price ratio for the rows of a
`Frame`, shape (n, len(QUANTILES)). Naive and ridge models are point forecasts (all quantiles equal);
their intervals come from conformal calibration (`conformal.py`)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from citrus.ml.features import COL, Frame

QUANTILES = (0.05, 0.10, 0.50, 0.90, 0.95)
MEDIAN = QUANTILES.index(0.50)

NAIVE_FAMILIES = ("naive_last", "naive_seasonal", "naive_last_year")
RIDGE_ALPHAS = (0.1, 1.0, 10.0)
# `*_resid` models learn the residual over the seasonal naive forecast (y - profile_delta), so they
# start from the strongest simple baseline; `combo` is the equal-weight mean of three medians fixed
# in advance (naive_seasonal, ridge@1, catboost), built in `evaluate.py`.
FAMILIES = (*NAIVE_FAMILIES, "ridge", "catboost", "ridge_resid", "catboost_resid", "combo")
COMBO_PARTS = ("naive_seasonal", "ridge@1", "catboost")

CATBOOST_PARAMS: dict[str, Any] = {
    "depth": 4,
    "iterations": 600,
    "learning_rate": 0.05,
    # Six crops: one-hot instead of target statistics, and plain boosting. ~10x faster on this data
    # size (chosen for run time, not for scores).
    "one_hot_max_size": 8,
    "boosting_type": "Plain",
    "thread_count": 4,  # fixed: CatBoost is deterministic for a given seed and thread count
}


class Fitted(Protocol):
    def predict(self, frame: Frame) -> np.ndarray: ...


def _point(values: np.ndarray) -> np.ndarray:
    return np.repeat(values.reshape(-1, 1), len(QUANTILES), axis=1)


@dataclass(frozen=True, slots=True)
class Naive:
    """`naive_last`: no change; `naive_seasonal`: the cutoff's seasonal profile change;
    `naive_last_year`: the same week last year relative to now. Missing inputs fall back to no change."""

    family: str

    def predict(self, frame: Frame) -> np.ndarray:
        n = len(frame)
        if self.family == "naive_last":
            v = np.zeros(n)
        elif self.family == "naive_seasonal":
            v = frame.X[:, COL["profile_delta"]]
        elif self.family == "naive_last_year":
            v = frame.X[:, COL["last_year_delta"]]
        else:
            raise ValueError(f"unknown naive family {self.family!r}")
        return _point(np.nan_to_num(v, nan=0.0))


def seasonal_offset(frame: Frame) -> np.ndarray:
    """The seasonal naive forecast per row (profile change, 0 where unknown)."""
    return np.nan_to_num(frame.X[:, COL["profile_delta"]], nan=0.0)


def _residual(frame: Frame) -> Frame:
    return Frame(
        horizon=frame.horizon,
        crop=frame.crop,
        origin=frame.origin,
        origin_price=frame.origin_price,
        X=frame.X,
        y=frame.y - seasonal_offset(frame),
    )


@dataclass(frozen=True, slots=True)
class Residual:
    """A model of y - seasonal naive; predictions add the seasonal naive back to every quantile."""

    inner: Fitted

    def predict(self, frame: Frame) -> np.ndarray:
        return self.inner.predict(frame) + seasonal_offset(frame).reshape(-1, 1)


def _design(frame: Frame, crops: tuple[str, ...]) -> np.ndarray:
    """Numeric features with NaN -> 0 plus a missing indicator per feature, and crop one-hot."""
    missing = np.isnan(frame.X)
    onehot = np.array([[1.0 if c == k else 0.0 for k in crops] for c in frame.crop]).reshape(
        len(frame), len(crops)
    )
    return np.hstack([np.nan_to_num(frame.X, nan=0.0), missing.astype(float), onehot])


@dataclass(frozen=True, slots=True)
class RidgeModel:
    crops: tuple[str, ...]
    pipeline: Any

    def predict(self, frame: Frame) -> np.ndarray:
        return _point(np.asarray(self.pipeline.predict(_design(frame, self.crops)), dtype=float))


def fit_ridge(train: Frame, alpha: float) -> RidgeModel:
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    crops = tuple(sorted(set(train.crop)))
    pipe = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
    pipe.fit(_design(train, crops), train.y)
    return RidgeModel(crops=crops, pipeline=pipe)


def _catboost_rows(frame: Frame) -> list[list[Any]]:
    return [[c, *row] for c, row in zip(frame.crop, frame.X.tolist(), strict=True)]


@dataclass(frozen=True, slots=True)
class CatBoostModel:
    model: Any

    def predict(self, frame: Frame) -> np.ndarray:
        from catboost import Pool

        if len(frame) == 0:
            return np.zeros((0, len(QUANTILES)))
        raw = np.asarray(self.model.predict(Pool(_catboost_rows(frame), cat_features=[0])), dtype=float)
        return np.sort(raw.reshape(len(frame), len(QUANTILES)), axis=1)  # no crossing quantiles


def fit_catboost(train: Frame, seed: int, params: dict[str, Any] | None = None) -> CatBoostModel:
    from catboost import CatBoostRegressor, Pool

    alphas = ",".join(f"{q:g}" for q in QUANTILES)
    model = CatBoostRegressor(
        loss_function=f"MultiQuantile:alpha={alphas}",
        random_seed=seed,
        verbose=False,
        allow_writing_files=False,
        **(params or CATBOOST_PARAMS),
    )
    model.fit(Pool(_catboost_rows(train), train.y, cat_features=[0]))
    return CatBoostModel(model=model)


def candidates(
    seed: int, catboost_params: dict[str, Any] | None = None, families: Sequence[str] | None = None
) -> dict[str, Callable[[Frame], Fitted]]:
    """Every model the evaluation fits: naive families, one ridge per alpha (plain and residual),
    catboost (plain and residual). `families` restricts the set (combo is built from its parts)."""
    out: dict[str, Callable[[Frame], Fitted]] = {f: (lambda _t, f=f: Naive(f)) for f in NAIVE_FAMILIES}
    for a in RIDGE_ALPHAS:
        out[f"ridge@{a:g}"] = lambda t, a=a: fit_ridge(t, a)
        out[f"ridge_resid@{a:g}"] = lambda t, a=a: Residual(fit_ridge(_residual(t), a))
    out["catboost"] = lambda t: fit_catboost(t, seed, catboost_params)
    out["catboost_resid"] = lambda t: Residual(fit_catboost(_residual(t), seed, catboost_params))
    if families is not None:
        wanted = set(families) | {"naive_last"}  # the skill baseline is always there
        if "combo" in wanted:
            wanted |= set(COMBO_PARTS)
        out = {k: v for k, v in out.items() if family_of(k) in wanted or k in wanted}
    return out


def family_of(candidate: str) -> str:
    return candidate.split("@", 1)[0]
