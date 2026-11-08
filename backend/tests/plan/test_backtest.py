from datetime import date

import numpy as np
import pytest

from citrus.plan import backtest
from citrus.risk.params import PROFILES
from citrus.simulation import model
from tests.plan.test_scenarios import GRADES_BPS, weekly
from tests.risk import synthetic


@pytest.fixture(scope="module")
def case() -> backtest.CropCase:
    return backtest.CropCase(
        code="TEST",
        params=PROFILES["orange"],
        window=(61, 120),
        plan_deadline_offset=14,
        seasonal_amplitude=0.15,
        points=weekly(date(2017, 9, 1), date(2025, 8, 31)),
    )


@pytest.fixture(scope="module")
def archive():
    return synthetic.archive(date(2015, 9, 1), date(2025, 8, 31), frost={date(2021, 12, 1): -7.0})


def run(case, archive, year):
    return backtest.run_case(
        case,
        archive,
        year,
        base_grades=model.grade_probabilities(1.0),
        rain_block_mm=2.0,
        grade_factors_bps=GRADES_BPS,
    )


def test_the_decision_is_made_at_the_season_opening(case) -> None:
    d = backtest.decision_for(case, 2023)
    assert d.as_of == date(2023, 10, 11)  # 1 Sep + 61 - 14 - 7 days
    assert d.window == (61, 120)


def test_the_oracle_bounds_every_policy(case, archive) -> None:
    results = [r for y in range(2019, 2025) if (r := run(case, archive, y)) is not None]
    assert len(results) == 6
    for r in results:
        oracle = r.revenue["her şeyi bilen"]
        assert all(v <= oracle + 1e-9 for v in r.revenue.values())
        assert 0.0 <= r.band_coverage <= 1.0
    for s in backtest.summarize(results):
        assert s.mean_regret >= -1e-12
        assert s.worst_regret >= s.mean_regret - 1e-12
    lines = backtest.report_lines(results)
    assert any("her şeyi bilen" in line for line in lines)


def test_too_little_price_history_is_skipped(case, archive) -> None:
    assert run(case, archive, 2018) is None  # one earlier price year only


def test_naive_day_follows_the_cosine_curve() -> None:
    flat = np.ones(11)
    assert backtest.naive_day(flat, 0.15) == 0  # edges tie, earliest wins
    falling = np.linspace(1.0, 0.5, 11)
    assert backtest.naive_day(falling, 0.15) == 0
