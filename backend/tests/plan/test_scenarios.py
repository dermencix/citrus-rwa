from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest

from citrus.data.series import WeekPoint, monday
from citrus.plan import scenarios
from citrus.risk.params import PROFILES
from citrus.simulation import model
from tests.risk import synthetic

GRADES_BPS = {1: 10000, 2: 8000, 3: 5500}
ORANGE = PROFILES["orange"]
DECISION = scenarios.Decision(year=2023, window=(61, 120), as_of=date(2023, 10, 11))


def weekly(
    first: date, last: date, price: float = 20.0, bump: dict[date, float] | None = None
) -> list[WeekPoint]:
    out = []
    w = monday(first)
    while w <= last:
        v = Decimal(str((bump or {}).get(w, price + (w.month % 3))))
        out.append(WeekPoint(w, v, v, Decimal(100_000), 5, True, False))
        w += timedelta(days=7)
    return out


def build(archive, points, decision=DECISION):
    return scenarios.build(
        archive,
        points,
        ORANGE,
        decision,
        base_grades=model.grade_probabilities(1.0),
        rain_block_mm=2.0,
        grade_factors_bps=GRADES_BPS,
    )


@pytest.fixture(scope="module")
def archive():
    return synthetic.archive(date(2015, 9, 1), date(2025, 8, 31))


@pytest.fixture(scope="module")
def points():
    return weekly(date(2017, 9, 1), date(2025, 8, 31))


def test_scenarios_are_the_cross_product_of_past_years(archive, points) -> None:
    sset = build(archive, points)
    assert sset.weather_years == tuple(range(2015, 2023))
    assert sset.price_years == tuple(range(2017, 2023))
    assert sset.r.shape == (8 * 6, DECISION.days)
    assert sset.w.sum() == pytest.approx(1.0)
    assert np.all(sset.r > 0)


def test_nothing_from_the_decision_date_on_is_used(archive, points) -> None:
    base = build(archive, points)
    later = [
        replace(p, real=Decimal(999), nominal=Decimal(999))
        if p.week + timedelta(days=7) > DECISION.as_of
        else p
        for p in points
    ]
    frost = {date(2023, 11, 15): -8.0, date(2024, 1, 10): -8.0}
    archive_later = synthetic.archive(date(2015, 9, 1), date(2025, 8, 31), frost=frost)
    other = build(archive_later, later)
    assert np.array_equal(base.r, other.r)
    assert base.digest == other.digest
    # an earlier frost does change the scenarios
    archive_past = synthetic.archive(date(2015, 9, 1), date(2025, 8, 31), frost={date(2020, 11, 15): -8.0})
    assert not np.array_equal(base.r, build(archive_past, points).r)


def test_the_price_level_is_scaled_and_clipped(archive) -> None:
    # the 4 weeks before the decision trade at 10x: the ratio is clipped to 2
    high = {monday(DECISION.as_of) - timedelta(weeks=k): 200.0 for k in range(1, 5)}
    pts = weekly(date(2017, 9, 1), date(2025, 8, 31), bump=high)
    paths = scenarios.price_paths(pts, DECISION)
    assert set(paths.ratios) == {2.0}
    flat = scenarios.price_paths(weekly(date(2017, 9, 1), date(2025, 8, 31)), DECISION)
    unscaled = flat.b_price / np.asarray(flat.ratios)[:, None]
    assert np.allclose(paths.b_price, 2 * unscaled)


def test_rain_moves_the_pick_to_the_next_dry_day() -> None:
    harvestable = np.array([[True, False, False, True, False]])
    nxt, wet = scenarios.pick_index(harvestable)
    assert nxt.tolist() == [[0, 3, 3, 3, 4]]
    assert wet.tolist() == [[False, False, False, False, True]]


def test_wet_pick_is_downgraded() -> None:
    from citrus.risk import rules

    m = 3
    path = rules.Path(
        survival=np.ones((1, m)),
        grades=np.tile(np.array([0.6, 0.3, 0.1]), (1, m, 1)),
        harvestable=np.array([[True, True, False]]),
        frost_dh=np.zeros((1, m)),
        cracked=np.zeros((1, m), dtype=bool),
    )
    _, grades, _ = scenarios.picked(path)
    assert grades[0, 0] == pytest.approx([0.6, 0.3, 0.1])
    assert grades[0, 2] == pytest.approx([0.54, 0.33, 0.13])


def test_no_history_raises(archive, points) -> None:
    early = scenarios.Decision(year=2017, window=(61, 120), as_of=date(2017, 10, 11))
    with pytest.raises(scenarios.ScenarioDataError):
        build(archive, points, early)
