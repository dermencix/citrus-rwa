"""Split-conformal intervals calibrated on past out-of-sample forecasts only.

Point forecasts (naive, ridge) get interval quantiles from the empirical quantiles of their signed
residuals. Quantile forecasts (catboost) get conformalized quantile regression (CQR): each central
interval is widened (or narrowed) by the calibration quantile of its conformity score. The median is
never moved, so point metrics do not depend on calibration.
"""

import math

import numpy as np

from citrus.ml.models import MEDIAN, QUANTILES

MIN_CALIBRATION = 30
# Central intervals as (lower index, upper index, nominal coverage) into QUANTILES.
INTERVALS = (
    (QUANTILES.index(0.10), QUANTILES.index(0.90), 0.80),
    (QUANTILES.index(0.05), QUANTILES.index(0.95), 0.90),
)


def _order_stat(sorted_scores: np.ndarray, level: float) -> float:
    """The ceil((n+1)·level)-th smallest score (finite-sample valid), clamped to the largest."""
    n = len(sorted_scores)
    k = min(n, max(1, math.ceil((n + 1) * level)))
    return float(sorted_scores[k - 1])


def calibrate_point(pred: np.ndarray, residuals: np.ndarray) -> np.ndarray:
    """pred: (n, Q) with equal columns; residuals: y - median of past forecasts."""
    out = pred.copy()
    if len(residuals) < MIN_CALIBRATION:
        return out
    r = np.sort(residuals)
    mid = pred[:, MEDIAN]
    for lo, hi, cov in INTERVALS:
        a = (1 - cov) / 2
        # lower bound: -(upper order statistic of -r), keeps the finite-sample guarantee per tail
        out[:, lo] = mid - _order_stat(np.sort(-r), 1 - a)
        out[:, hi] = mid + _order_stat(r, 1 - a)
    return out


def calibrate_quantile(pred: np.ndarray, past_pred: np.ndarray, past_y: np.ndarray) -> np.ndarray:
    """CQR: E = quantile of max(lo - y, y - hi) over the calibration set; interval [lo - E, hi + E]."""
    out = pred.copy()
    if len(past_y) < MIN_CALIBRATION:
        return out
    for lo, hi, cov in INTERVALS:
        scores = np.sort(np.maximum(past_pred[:, lo] - past_y, past_y - past_pred[:, hi]))
        e = _order_stat(scores, cov)
        out[:, lo] = pred[:, lo] - e
        out[:, hi] = pred[:, hi] + e
    # keep the quantiles ordered after widening
    out[:, : MEDIAN + 1] = np.minimum.accumulate(out[:, : MEDIAN + 1][:, ::-1], axis=1)[:, ::-1]
    out[:, MEDIAN:] = np.maximum.accumulate(out[:, MEDIAN:], axis=1)
    return out
