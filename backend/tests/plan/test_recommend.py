import numpy as np
import pytest

from citrus.plan import cvar, recommend, track
from citrus.risk import rules
from tests.plan.test_scenarios import build


@pytest.fixture(scope="module")
def sset():
    from datetime import date

    from tests.plan.test_scenarios import weekly
    from tests.risk import synthetic

    archive = synthetic.archive(
        date(2015, 9, 1), date(2025, 8, 31), frost={date(2019, 12, 20): -6.0, date(2021, 12, 1): -7.0}
    )
    return build(archive, weekly(date(2017, 9, 1), date(2025, 8, 31)))


def test_splits_are_the_lp_optimum_for_every_lambda(sset) -> None:
    rec = recommend.recommend(sset)
    assert [s.lam for s in rec.splits] == list(cvar.LAMBDAS)
    for split in rec.splits:
        lp = cvar.solve(sset.r, sset.w, lam=split.lam, alpha=0.9)
        assert split.mean == pytest.approx(lp.mean)
        assert split.tail == pytest.approx(lp.tail)
        assert sum(s for _, s in split.shares) == pytest.approx(1.0, abs=1e-5)
        assert all(s >= recommend.MIN_SHARE for _, s in split.shares)
    assert rec.scenarios == sset.r.shape[0]
    assert rec.digest == sset.digest
    assert recommend.lam_key(0.25) == "0.25" and recommend.lam_key(1.0) == "1"


def test_day_parts_explain_the_mean(sset) -> None:
    rec = recommend.recommend(sset)
    assert len(rec.days) == sset.r.shape[1]
    for d in rec.days:
        assert 0 < d.survival <= 1 and 0 <= d.p_rain <= 1 and 0 <= d.p_loss <= 1
        assert d.tail95 <= d.tail90 + 1e-9 and d.tail90 <= d.mean + 1e-9
        # price x fruit left x quality reproduces the mean up to the weather-price covariance
        assert d.price_b * d.survival * d.quality == pytest.approx(d.mean, rel=0.1)


def test_realized_values_follow_rain_and_prices() -> None:
    m = 4
    path = rules.Path(
        survival=np.array([[1.0, 0.9, 0.8, 0.7]]),
        grades=np.tile(np.array([1.0, 0.0, 0.0]), (1, m, 1)),
        harvestable=np.array([[True, False, True, False]]),
        frost_dh=np.zeros((1, m)),
        cracked=np.zeros((1, m), dtype=bool),
    )
    prices = track.price_matrix(
        {(d, g): (10 + d) * 10**15 * (4 - g) for d in range(m) for g in (1, 2, 3)}, range(m)
    )
    assert prices[0, 0] == pytest.approx(30.0)  # 10e15 wei/g * 3 = 30 SIM/kg
    values = track.realized_values(path, prices)
    assert values[0] == pytest.approx(30.0)
    assert values[1] == pytest.approx(values[2]) == pytest.approx(0.8 * 36.0)  # rain on day 1 -> day 2
    # no harvestable day left: wet pick on the last day, 10% of A moves to B
    assert values[3] == pytest.approx(0.7 * (0.9 * 39.0 + 0.1 * 26.0))
