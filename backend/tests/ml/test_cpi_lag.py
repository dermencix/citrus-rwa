"""The CPI publication-lag experiment (`citrus ml cpi-lag`): the real-time series never uses an index
published after a week's decision day, and the comparison scores the right rows."""

import math
from datetime import date
from decimal import Decimal

import pytest

from citrus.data.series import WeekPoint
from citrus.ml import cpi_lag
from citrus.ml.evaluate import Evaluation, Forecast
from citrus.ml.models import QUANTILES

CPI = {date(2023, m, 1): Decimal(100 + 3 * m) for m in range(1, 13)} | {date(2024, 1, 1): Decimal(140)}


def point(week: date, nominal: str) -> WeekPoint:
    return WeekPoint(
        week=week,
        nominal=Decimal(nominal),
        real=Decimal(0),
        volume_kg=Decimal(50_000),
        days=5,
        in_season=True,
        cpi_carried=False,
    )


@pytest.mark.parametrize(
    ("day", "month"),
    [
        (date(2023, 3, 2), date(2023, 1, 1)),  # February's CPI is not out before 3 March
        (date(2023, 3, 3), date(2023, 2, 1)),
        (date(2023, 1, 2), date(2022, 11, 1)),  # across the year; nothing that old in CPI -> None
    ],
)
def test_published_by_follows_the_lag_rule(day: date, month: date) -> None:
    expected = month if month in CPI else None
    assert cpi_lag.published_by(day, CPI) == expected


def test_realtime_series_uses_only_the_index_known_on_the_decision_day() -> None:
    # Week of Monday 2023-05-22 (Thursday in May) completes 28 May: April's index is out, May's not.
    w = date(2023, 5, 22)
    [p] = cpi_lag.realtime_points([point(w, "10.0000")], CPI, date(2024, 1, 1))
    assert cpi_lag.decision_day(w) == date(2023, 5, 29)
    assert p.real == (Decimal(10) * CPI[date(2024, 1, 1)] / CPI[date(2023, 4, 1)]).quantize(Decimal("0.0001"))
    assert p.cpi_carried  # deflated with another month's index than its own
    # Changing every index published after the decision day (May on) changes nothing.
    later = {m: (v * 2 if date(2023, 5, 1) <= m < date(2024, 1, 1) else v) for m, v in CPI.items()}
    assert cpi_lag.realtime_points([point(w, "10.0000")], later, date(2024, 1, 1)) == [p]
    # A week before any published index is dropped.
    assert cpi_lag.realtime_points([point(date(2023, 1, 9), "10.0000")], CPI, date(2024, 1, 1)) == []


def _forecast(origin: date, horizon: int, price: float, actual: float, median: float) -> Forecast:
    q = tuple(median for _ in QUANTILES)
    return Forecast("WASHINGTON", origin, horizon, "f", origin, price, q, actual)


def test_compare_splits_by_month_crossing_and_scores_on_the_same_rows() -> None:
    same = date(2023, 1, 2)  # +1 week: still January
    crossing = date(2023, 1, 23)  # +1 week (2023-01-30, Thursday 2 Feb): February
    final = Evaluation(
        "h", {}, forecasts=[_forecast(same, 1, 10, 0.1, 0.0), _forecast(crossing, 1, 20, 0.0, 0.1)]
    )
    rt = Evaluation(
        "h", {}, forecasts=[_forecast(same, 1, 11, 0.2, 0.1), _forecast(crossing, 1, 19, 0.0, 0.0)]
    )
    cells = {c.crossing: c for c in cpi_lag.compare(final, rt, {1: "f"})}
    assert {c.period for c in cells.values()} == {"test"}
    a = cells[False]
    assert a.n == 1
    assert a.mae_final == pytest.approx(abs(10 * math.exp(0.1) - 10))
    assert a.mae_realtime == pytest.approx(abs(11 * math.exp(0.2) - 11 * math.exp(0.1)))
    assert a.mae_realtime_common == pytest.approx(abs(10 * math.exp(0.1) - 10 * math.exp(0.1)))
    b = cells[True]
    assert b.mae_final == pytest.approx(abs(20 - 20 * math.exp(0.1)))
    assert b.mae_realtime_common == pytest.approx(0.0)
