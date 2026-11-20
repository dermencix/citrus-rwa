"""Real data in the simulation: replay/bootstrap price mapping, gap filling, grades, weather replay
and scenario validation."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.orm import Session

from citrus.data.series import cpi_by_month, wei_per_gram
from citrus.data.specs import MarketSeriesSpec, PriceSourceSpec, WeatherSourceSpec
from citrus.db.models import CpiMonthly, MarketPrice, WeatherDaily
from citrus.simulation import real
from citrus.simulation.scenario import ScenarioV2, load_scenario_v2, make_rng
from tests.evidence import recompute_prices

SMALL = Path(__file__).resolve().parents[1] / "fixtures" / "scenario-small.yaml"
BASE = date(2024, 1, 1)


def scenario(**prices: object) -> ScenarioV2:
    sc = load_scenario_v2(SMALL)
    crops = [c.model_copy(update={"market_series": MarketSeriesSpec(products=(c.code,))}) for c in sc.crops]
    spec = PriceSourceSpec(base_month=BASE, min_weekly_volume_t=Decimal(1), **prices)  # type: ignore[arg-type]
    return sc.model_copy(update={"crops": crops, "prices": spec})


@pytest.fixture
def two_years(db: Session) -> Session:
    """Constant CPI; WASHINGTON trades every Monday from 2023-09-04 to 2025-08-25, price = 10 + week %
    3; POMEGRANATE only in Oct-Nov at 20."""
    m = date(2023, 1, 1)
    while m <= date(2025, 12, 1):
        db.add(CpiMonthly(month=m, index=Decimal(100), source="t"))
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    d = date(2023, 9, 4)
    i = 0
    while d <= date(2025, 8, 25):
        db.add(_row(d, "WASHINGTON", Decimal(10 + i % 3)))
        if d.month in (10, 11):
            db.add(_row(d, "POMEGRANATE", Decimal(20)))
        d += timedelta(days=7)
        i += 1
    db.flush()
    return db


def _row(day: date, product: str, price: Decimal) -> MarketPrice:
    return MarketPrice(
        source="halgov",
        trade_date=day,
        product=product,
        variety="X",
        kind="conventional",
        unit="Kg",
        avg_price=price,
        volume=Decimal(5_000),
        raw_file="t",
    )


def test_replay_maps_days_to_real_weeks_and_scales_grades(two_years: Session) -> None:
    sc = scenario(mode="replay", replay_start=date(2023, 9, 4))
    wash = sc.crops[0]
    points = real.crop_points(two_years, sc, wash)
    rp = real.crop_prices(sc, wash, points, range(0, 10), make_rng(1, 5, 0), [])
    assert rp.source[0] == "halgov" and rp.week[0].week == date(2023, 9, 4)
    assert rp.week[7].week == date(2023, 9, 11)  # day 7 -> the next real week
    b = wei_per_gram(Decimal(10))
    factors = sc.hal.grade_factors_bps
    assert rp.prices[(0, 2)] == b
    assert rp.prices[(0, 1)] == b * factors[1] // factors[2]  # A above the national average
    assert rp.prices[(0, 3)] == b * factors[3] // factors[2]
    assert rp.series_hash.startswith("0x")


def test_published_price_is_recomputed_from_its_evidence_even_after_a_data_refresh(db: Session) -> None:
    """The evidence carries the rows the price was computed from, read together with it at plan time:
    a refresh of the data before the report is published changes neither."""
    for month, index in ((date(2023, 9, 1), "95.5"), (date(2023, 10, 1), "97.25"), (BASE, "103.1")):
        db.add(CpiMonthly(month=month, index=Decimal(index), source="t"))
    rows = [  # week of Monday 2023-10-02: several days and varieties, one row without volume
        (date(2023, 10, 2), "A", "11.40", 3_200),
        (date(2023, 10, 2), "B", "9.85", 7_700),
        (date(2023, 10, 4), "A", "12.05", 1_150),
        (date(2023, 10, 6), "B", "10.10", 0),
    ]
    for day, variety, price, volume in rows:
        db.add(
            MarketPrice(
                source="halgov",
                trade_date=day,
                product="WASHINGTON",
                variety=variety,
                kind="conventional",
                unit="Kg",
                avg_price=Decimal(price),
                volume=Decimal(volume),
                raw_file=f"{day}.xls",
            )
        )
    db.flush()
    sc = scenario(mode="replay", replay_start=date(2023, 10, 2))
    sc = sc.model_copy(update={"price_scenario": "test", "price_scenarios": {"test": 1.15}})
    assert sc.price_multiplier == 1.15
    wash = sc.crops[0]
    weekly = real.crop_series(db, sc, wash)
    rp = real.crop_prices(sc, wash, weekly.points, range(0, 7), make_rng(1, 5, 0), [])
    prices = {g: rp.prices[(3, g)] for g in (1, 2, 3)}

    # The data is refreshed before day 3's report goes out.
    db.execute(update(MarketPrice).where(MarketPrice.variety == "A").values(avg_price=Decimal("30.00")))
    db.flush()
    payload = real.price_evidence(sc, wash, 3, prices, rp.source[3], rp.week[3], weekly.rows)
    assert payload["kind"] == "halgov" and len(payload["rows"]) == 4
    assert payload["prices_wei_per_gram"] == recompute_prices(payload, cpi_by_month(db), sc)
    # Read again now, the rows (and the price they give) are different: pinning them is what matters.
    again = real.crop_series(db, sc, wash)
    assert again.rows[date(2023, 10, 2)] != payload["rows"]
    assert again.points[0].real != rp.week[3].real


def test_off_season_days_are_filled_from_the_nearest_real_week(two_years: Session) -> None:
    sc = scenario(mode="replay", replay_start=date(2023, 9, 4))
    nar = sc.crops[1]
    rp = real.crop_prices(sc, nar, real.crop_points(two_years, sc, nar), range(0, 120), make_rng(1, 5, 0), [])
    assert rp.source[0] == "model-fill" and rp.week[0].week == date(2023, 10, 2)  # September: no pomegranates
    assert rp.source[35] == "halgov"  # 2023-10-09
    assert all(p > 0 for p in rp.prices.values())
    # Pomegranates trade 2023-10-02 .. 2023-11-27: four September weeks are filled from 10-02 (up to
    # 28 days away), five weeks from 12-04 to 2024-01-01 (day 119) from 11-27 (up to 35 days away).
    assert rp.fill_stats() == {"filled_days": 28 + 29, "filled_weeks": 9, "max_fill_distance_days": 35}
    wash_points = real.crop_points(two_years, sc, sc.crops[0])
    wash = real.crop_prices(sc, sc.crops[0], wash_points, range(0, 120), make_rng(1, 5, 0), [])
    assert wash.fill_stats() == {"filled_days": 0, "filled_weeks": 0, "max_fill_distance_days": 0}


def test_a_marketing_year_missing_in_the_middle_is_not_in_the_bootstrap_pool(db: Session) -> None:
    """Trades in 2022/23 and 2024/25 only: 2023/24 lies between the first and last trade date but has
    no data, so it is not drawn."""
    for start, end in ((date(2022, 9, 1), date(2023, 8, 31)), (date(2024, 9, 1), date(2025, 8, 31))):
        d = start
        while d <= end:
            db.add(_row(d, "WASHINGTON", Decimal(10)))
            d += timedelta(days=1)
    db.add(_row(date(2024, 1, 15), "WASHINGTON", Decimal(10)))  # a lone day does not make a year
    db.flush()
    assert real.data_years(db) == [2022, 2024]


def test_year_coverage_counts_weeks_and_the_longest_gap() -> None:
    year = [date(2022, 9, 1) + timedelta(days=i) for i in range(365)]
    full = real.year_coverage(set(year), 2022)
    assert (full.weeks, full.weeks_total, full.longest_gap_days, full.eligible) == (53, 53, 0, True)
    # A gap of exactly MAX_GAP_DAYS is accepted, one day more is not.
    seven = set(year) - {date(2023, 1, 2) + timedelta(days=i) for i in range(real.MAX_GAP_DAYS)}
    assert real.year_coverage(seven, 2022).longest_gap_days == 7 and real.year_coverage(seven, 2022).eligible
    eight = seven - {date(2023, 1, 9)}
    assert real.year_coverage(eight, 2022).longest_gap_days == 8
    assert not real.year_coverage(eight, 2022).eligible
    # Missing days at either end of the year count as a gap too.
    late = {d for d in year if d >= date(2022, 9, 9)}
    edge = real.year_coverage(late, 2022)
    assert edge.longest_gap_days == 8 and not edge.eligible
    # Mondays only: every week covered, gaps of six days -> eligible (the weekly series needs no more).
    mondays = {d for d in year if d.weekday() == 0}
    weekly = real.year_coverage(mondays, 2022)
    assert weekly.weeks == 52 and weekly.weeks_total == 53 and weekly.eligible
    # No gap over seven days, but every other week empty (Monday and Sunday of the others).
    sparse = {d for d in year if (d - date(2022, 8, 29)).days // 7 % 2 == 0 and d.weekday() in (0, 6)}
    cov = real.year_coverage(sparse, 2022)
    assert cov.longest_gap_days == 7 and cov.weeks == 27 and not cov.eligible


def test_bootstrap_draws_the_same_real_year_for_every_crop(two_years: Session) -> None:
    sc = scenario(mode="bootstrap")
    assert real.data_years(two_years) == [2023, 2024]  # Sep 2023 - Aug 2025
    days = range(0, 400)
    a = real.real_dates(sc, days, [2023, 2024], make_rng(7, 5, 0))
    b = real.real_dates(sc, days, [2023, 2024], make_rng(7, 5, 0))
    assert a == b  # deterministic per seed
    assert a[0] in (date(2023, 9, 1), date(2024, 9, 1))
    assert a[1] - a[0] == timedelta(days=1)
    with pytest.raises(real.RealDataError, match="bootstrap"):
        real.real_dates(
            sc.model_copy(update={"prices": PriceSourceSpec(mode="bootstrap", bootstrap_years=(1999,))}),
            days,
            [2023],
            make_rng(7, 5, 0),
        )


def test_missing_real_prices_fail_loudly(db: Session) -> None:
    db.add(CpiMonthly(month=BASE, index=Decimal(100), source="t"))
    db.flush()
    sc = scenario(mode="replay", replay_start=date(2023, 9, 4))
    with pytest.raises(real.RealDataError, match="no real prices"):
        real.crop_prices(
            sc, sc.crops[0], real.crop_points(db, sc, sc.crops[0]), range(3), make_rng(1, 5, 0), []
        )


def test_weather_replay_cycles_years_and_needs_complete_data(db: Session) -> None:
    d = date(2019, 10, 1)
    while d <= date(2022, 3, 31):
        db.add(
            WeatherDaily(
                location="kumluca",
                day=d,
                tmax=Decimal(20),
                tmin=Decimal(5),
                precipitation=Decimal(1),
                et0=Decimal(1),
                source="t",
            )
        )
        d += timedelta(days=1)
    db.flush()
    sc = load_scenario_v2(SMALL).model_copy(
        update={"weather": WeatherSourceSpec(mode="replay", years=(2021, 2020))}
    )
    assert [real.season_weather(db, sc, i)[1] for i in range(3)] == [2021, 2020, 2021]
    assert real.season_weather(db, sc, 0)[0] == pytest.approx(1.0, abs=0.01)
    missing = sc.model_copy(update={"weather": WeatherSourceSpec(mode="replay", years=(2023,))})
    with pytest.raises(real.RealDataError, match="incomplete"):
        real.season_weather(db, missing, 0)
    # A row with an empty measurement is not a measured day: replay refuses the season.
    db.get(WeatherDaily, ("kumluca", date(2022, 1, 20))).tmin = None  # type: ignore[union-attr]
    db.flush()
    with pytest.raises(real.RealDataError, match="incomplete"):
        real.season_weather(db, sc, 0)
    assert real.season_weather(db, sc, 1)[1] == 2020  # the other year is unaffected


def test_dated_weather_uses_the_real_marketing_year_and_can_leave_out_frost(db: Session) -> None:
    d = date(2019, 10, 1)
    while d <= date(2022, 3, 31):
        cold = d == date(2021, 1, 15)
        db.add(
            WeatherDaily(
                location="kumluca",
                day=d,
                tmax=Decimal(20),
                tmin=Decimal(-3 if cold else 5),
                precipitation=Decimal(1),
                et0=Decimal(1),
                source="t",
            )
        )
        d += timedelta(days=1)
    db.flush()
    sc = load_scenario_v2(SMALL)
    assert real.marketing_year_of(date(2021, 1, 15)) == 2020
    assert real.marketing_year_of(date(2021, 9, 1)) == 2021
    with_frost = real.season_weather_of_year(db, sc, 2020)
    without = real.season_weather_of_year(db, sc, 2020, frost=False)
    assert without - with_frost == pytest.approx(sc.weather.rule.frost_per_day)


def test_scenario_validation_for_real_modes() -> None:
    sc = load_scenario_v2(SMALL)
    raw = sc.model_dump()
    with pytest.raises(ValidationError, match="market_series"):
        ScenarioV2.model_validate({**raw, "prices": {"mode": "replay", "replay_start": "2023-09-01"}})
    with_series = {**raw, "crops": [{**c, "market_series": {"products": ["X"]}} for c in raw["crops"]]}
    with pytest.raises(ValidationError, match="replay_start"):
        ScenarioV2.model_validate({**with_series, "prices": {"mode": "replay"}})
    with pytest.raises(ValidationError, match=r"weather.years"):
        ScenarioV2.model_validate({**raw, "weather": {"mode": "replay"}})
    assert (
        ScenarioV2.model_validate({**with_series, "prices": {"mode": "bootstrap"}}).prices.mode == "bootstrap"
    )
