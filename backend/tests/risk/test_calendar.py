from datetime import date

import numpy as np
import pytest
from numpy.random import default_rng

from citrus.risk import calendar, sensitivity
from citrus.risk.params import PROFILES, swept
from tests.risk import synthetic

SATSUMA = PROFILES["satsuma"]
BASE = (0.6, 0.3, 0.1)
WINDOW = (30, 180)


def test_climatology_averages_years_and_reports_frost_share() -> None:
    frost = {date(2001, 1, 10): -5.0}  # marketing year 2000, offset 131
    archive = synthetic.archive(date(1998, 9, 1), date(2003, 8, 31), frost=frost)
    exp = calendar.climatology(archive, SATSUMA, WINDOW, [1998, 1999, 2000, 2001], BASE, 2.0)
    assert exp.years == (1998, 1999, 2000, 2001)
    k = 131 - WINDOW[0]
    assert exp.p_frost[k] == pytest.approx(0.25)
    assert exp.survival[k - 1] > exp.survival[k]
    assert np.allclose(exp.grades.sum(axis=1), 1.0)


def test_climatology_is_as_of_the_years_it_is_given() -> None:
    clean = synthetic.archive(date(1998, 9, 1), date(2003, 8, 31))
    later_frost = synthetic.archive(
        date(1998, 9, 1), date(2003, 8, 31), frost={date(2002, 1, 5): -6.0, date(2003, 1, 5): -6.0}
    )
    years = calendar.reference_years(2001, first=1998)  # playing 2001/02: 1998/99-2000/01 only
    a = calendar.climatology(clean, SATSUMA, WINDOW, years, BASE, 2.0)
    b = calendar.climatology(later_frost, SATSUMA, WINDOW, years, BASE, 2.0)
    assert np.array_equal(a.survival, b.survival) and np.array_equal(a.grades, b.grades)
    c = calendar.climatology(later_frost, SATSUMA, WINDOW, [*years, 2001], BASE, 2.0)
    assert not np.array_equal(a.survival, c.survival)  # the check above is not vacuous


def test_incomplete_years_are_skipped() -> None:
    archive = synthetic.archive(date(1999, 9, 1), date(2001, 1, 1))
    exp = calendar.climatology(archive, SATSUMA, WINDOW, [1999, 2000], BASE, 2.0)
    assert exp.years == (1999,)
    with pytest.raises(ValueError, match="no complete"):
        calendar.climatology(archive, SATSUMA, WINDOW, [2005], BASE, 2.0)


def test_weekly_calendar() -> None:
    daily = {}
    for y in (2000, 2001):
        for d in calendar.season_days(y, 0, 370):
            cold = d == date(2001, 1, 12)
            daily[d] = (
                36.0 if d == date(2000, 9, 3) else 20.0,
                -2.5 if cold else 8.0,
                3.0 if d.day == 1 else 0.0,
            )
    weeks = calendar.weekly_calendar(daily, [2000, 2001])
    jan = next(w for w in weeks if w.week == (date(2001, 1, 12) - date(2000, 9, 1)).days // 7)
    assert jan.p_frost == 0.5 and jan.p_hard_frost == 0.5
    assert weeks[0].p_heat == 0.5
    assert 0 < weeks[0].rain_day_share < 0.2


def test_sobol_matches_ishigami() -> None:
    pi = np.pi
    res = sensitivity.sobol(sensitivity.ishigami, [(-pi, pi)] * 3, 20_000, default_rng(1))
    assert res.first == pytest.approx([0.314, 0.442, 0.0], abs=0.03)
    assert res.total == pytest.approx([0.558, 0.442, 0.244], abs=0.03)
    # A large output mean must not swamp the first-order estimate.
    shifted = sensitivity.sobol(
        lambda x: sensitivity.ishigami(x) + 1e4, [(-pi, pi)] * 3, 20_000, default_rng(1)
    )
    assert shifted.first == pytest.approx(res.first, abs=1e-6)


def test_tornado_and_model_sobol_on_the_rules() -> None:
    temps, rain = synthetic.arrays(200, frost={60: -4.0, 120: -3.0}, years=2)
    base = np.array(BASE)

    def g(p: object) -> float:
        return sensitivity.outcome(p, temps, rain, 30, base)  # type: ignore[arg-type]

    bars = sensitivity.tornado(SATSUMA, swept(SATSUMA), g)
    assert bars[0].swing >= bars[-1].swing
    by_name = {b.name: b for b in bars}
    assert by_name["k_loss"].at_high < by_name["k_loss"].at_low  # more loss per degree-hour
    res = sensitivity.model_sobol(SATSUMA, ["k_loss", "grid_bias"], g, 64, default_rng(0))
    assert res.evaluations == 64 * 4
    assert np.all(res.total >= -0.05)
