import numpy as np
import pytest

from citrus.ml import conformal, metrics
from citrus.ml.models import QUANTILES


def test_pinball_matches_hand_computation() -> None:
    y = np.array([0.0])
    q = np.array([[-0.2, -0.1, 0.0, 0.1, 0.2]])
    # tau*(y-q) where y >= q, (tau-1)*(y-q) where y < q
    expected = (0.05 * 0.2 + 0.10 * 0.1 + 0 + 0.1 * 0.1 + 0.05 * 0.2) / 5
    assert metrics.pinball(y, q) == pytest.approx(expected)


def test_score_on_known_values() -> None:
    price = np.array([10.0, 20.0])
    y = np.array([np.log(1.1), np.nan])  # second row: target unknown, skipped
    q = np.tile(np.log([0.9, 0.95, 1.0, 1.2, 1.3]), (2, 1))
    s = metrics.score(price, y, q)
    assert s is not None
    assert s.n == 1
    assert s.mae == pytest.approx(1.0)  # actual 11, predicted 10
    assert s.mape == pytest.approx(100 / 11)
    assert (s.coverage80, s.coverage90) == (1.0, 1.0)
    assert s.width80 == pytest.approx(100 * (1.2 - 0.95))
    assert metrics.score(price, np.array([np.nan, np.nan]), q) is None


def _coverage(q: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    lo80, hi80 = QUANTILES.index(0.10), QUANTILES.index(0.90)
    lo90, hi90 = QUANTILES.index(0.05), QUANTILES.index(0.95)
    c80 = float(np.mean((q[:, lo80] <= y) & (y <= q[:, hi80])))
    c90 = float(np.mean((q[:, lo90] <= y) & (y <= q[:, hi90])))
    return c80, c90


def test_point_conformal_reaches_nominal_coverage_on_iid_noise() -> None:
    rng = np.random.default_rng(1)
    cal = rng.normal(0, 1, 3_000)
    y = rng.normal(0, 1, 20_000)
    q = conformal.calibrate_point(np.zeros((len(y), len(QUANTILES))), cal)
    c80, c90 = _coverage(q, y)
    assert c80 == pytest.approx(0.80, abs=0.04)
    assert c90 == pytest.approx(0.90, abs=0.03)


def test_cqr_widens_too_narrow_quantiles() -> None:
    rng = np.random.default_rng(2)
    narrow = np.tile(np.array([-0.3, -0.2, 0.0, 0.2, 0.3]), (1, 1))  # true sd is 1
    cal_y = rng.normal(0, 1, 3_000)
    y = rng.normal(0, 1, 20_000)
    q = conformal.calibrate_quantile(
        np.repeat(narrow, len(y), axis=0), np.repeat(narrow, len(cal_y), axis=0), cal_y
    )
    assert _coverage(np.repeat(narrow, len(y), axis=0), y)[0] < 0.3
    c80, c90 = _coverage(q, y)
    assert c80 == pytest.approx(0.80, abs=0.04)
    assert c90 == pytest.approx(0.90, abs=0.03)
    assert np.all(np.diff(q, axis=1) >= 0)


def test_too_little_calibration_keeps_raw_intervals() -> None:
    raw = np.zeros((3, len(QUANTILES)))
    assert np.array_equal(conformal.calibrate_point(raw, np.ones(5)), raw)
