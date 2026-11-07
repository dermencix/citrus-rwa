"""Point and interval metrics on the price level (MAE, MAPE) and on the log ratio (coverage, pinball)."""

from dataclasses import dataclass

import numpy as np

from citrus.ml.models import MEDIAN, QUANTILES

Q05, Q10, Q90, Q95 = (QUANTILES.index(q) for q in (0.05, 0.10, 0.90, 0.95))


@dataclass(frozen=True, slots=True)
class Scores:
    n: int
    mae: float  # base-month TL/kg
    mape: float  # %
    coverage80: float  # share of actuals inside [q10, q90]
    coverage90: float  # share inside [q05, q95]
    width80: float  # mean (exp(q90) - exp(q10)) * 100, % of the origin price
    pinball: float  # mean pinball loss over the quantiles, log scale


def pinball(y: np.ndarray, q: np.ndarray) -> float:
    """Mean over rows and quantile levels of max(tau·(y-q), (tau-1)·(y-q))."""
    taus = np.array(QUANTILES)
    diff = y.reshape(-1, 1) - q
    return float(np.mean(np.maximum(taus * diff, (taus - 1) * diff)))


def score(origin_price: np.ndarray, y: np.ndarray, q: np.ndarray) -> Scores | None:
    """Rows with a known target only. None when there are none."""
    known = ~np.isnan(y)
    if not known.any():
        return None
    p0, yk, qk = origin_price[known], y[known], q[known]
    actual = p0 * np.exp(yk)
    pred = p0 * np.exp(qk[:, MEDIAN])
    err = np.abs(actual - pred)
    return Scores(
        n=int(known.sum()),
        mae=float(err.mean()),
        mape=float(100 * np.mean(err / actual)),
        coverage80=float(np.mean((qk[:, Q10] <= yk) & (yk <= qk[:, Q90]))),
        coverage90=float(np.mean((qk[:, Q05] <= yk) & (yk <= qk[:, Q95]))),
        width80=float(100 * np.mean(np.exp(qk[:, Q90]) - np.exp(qk[:, Q10]))),
        pinball=pinball(yk, qk),
    )
