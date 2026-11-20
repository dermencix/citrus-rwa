"""Weekly real prices, season weather features, baseline scores and dataset files."""

import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from citrus.data.baseline import same_week_last_year, score, score_common
from citrus.data.check import find_outliers, run_check
from citrus.data.datasets import CropSeries, antalya_hal_daily, build_all
from citrus.data.series import (
    WeekPoint,
    content_hash,
    season_features,
    weather_factor,
    weekly_real_prices,
    wei_per_gram,
)
from citrus.data.specs import MarketSeriesSpec, PriceSourceSpec, WeatherRule
from citrus.db.models import CpiMonthly, MarketPrice, WeatherDaily


def price(
    day: date, product: str, variety: str, p: str, vol: int, kind: str = "conventional", **kw: object
) -> MarketPrice:
    return MarketPrice(
        source="halgov",
        trade_date=day,
        product=product,
        variety=variety,
        kind=kind,
        unit="Kg",
        avg_price=Decimal(p),
        volume=Decimal(vol),
        raw_file=f"{day + timedelta(days=1)}.xls",
        **kw,
    )


@pytest.fixture
def market(db: Session) -> Session:
    db.add_all(
        [
            CpiMonthly(month=date(2024, 1, 1), index=Decimal(100), source="t"),
            CpiMonthly(month=date(2024, 2, 1), index=Decimal(200), source="t"),
            # Week of Mon 2024-01-29: Thursday is 2024-02-01 -> February CPI.
            price(date(2024, 1, 29), "PORTAKAL", "FİNİKE", "10", 30_000),
            price(date(2024, 1, 30), "PORTAKAL", "FİNİKE", "20", 10_000),
            price(date(2024, 1, 30), "PORTAKAL", "VALENCİA", "99", 50_000),  # other variety
            price(date(2024, 1, 31), "PORTAKAL", "FİNİKE", "500", 1, excluded=True),  # outlier
            price(date(2024, 1, 31), "PORTAKAL", "FİNİKE", "90", 5_000, kind="organic"),
            # Week of Mon 2024-01-22 (January), low volume.
            price(date(2024, 1, 22), "PORTAKAL", "FİNİKE", "8", 2_000),
            # A month without CPI: carried forward.
            price(date(2024, 3, 4), "PORTAKAL", "FİNİKE", "30", 40_000),
        ]
    )
    db.flush()
    return db


def test_weekly_real_prices_vwap_deflation_and_filters(market: Session) -> None:
    spec = MarketSeriesSpec(products=("PORTAKAL",), varieties=("FİNİKE",))
    points = weekly_real_prices(market, spec, base_month=date(2024, 2, 1), min_weekly_volume_t=Decimal(20))
    by_week = {p.week: p for p in points}
    jan22, jan29, mar4 = date(2024, 1, 22), date(2024, 1, 29), date(2024, 3, 4)
    assert list(by_week) == [jan22, jan29, mar4]
    # (10*30000 + 20*10000) / 40000 = 12.5; February CPI = base -> real = nominal.
    assert (by_week[jan29].nominal, by_week[jan29].real, by_week[jan29].days) == (
        Decimal("12.5"),
        Decimal("12.5"),
        2,
    )
    assert by_week[jan29].in_season
    # January CPI is half of February's: real = 8 * 200 / 100.
    assert by_week[jan22].real == Decimal(16) and not by_week[jan22].in_season
    assert by_week[mar4].cpi_carried and by_week[mar4].real == Decimal(30)

    every_variety = weekly_real_prices(
        market, MarketSeriesSpec(products=("PORTAKAL",)), base_month=date(2024, 2, 1)
    )
    assert next(p for p in every_variety if p.week == jan29).volume_kg == Decimal(90_000)


def test_weekly_real_prices_needs_cpi(db: Session) -> None:
    with pytest.raises(ValueError, match="no CPI"):
        weekly_real_prices(db, MarketSeriesSpec(products=("NAR",)), base_month=date(2026, 10, 1))


def test_units_and_hash() -> None:
    assert wei_per_gram(Decimal(30)) == 3 * 10**16  # 30 TL/kg = 0.03 SIM/g
    assert wei_per_gram(Decimal("0.0000000000000000001")) == 0
    p = WeekPoint(date(2024, 1, 1), Decimal(1), Decimal(2), Decimal(3), 1, True, False)
    assert content_hash([p]) == content_hash([p]) and content_hash([p]) != content_hash([])
    assert content_hash([p]).startswith("0x") and len(content_hash([p])) == 66


def weather(
    db: Session, start: date, end: date, tmin: float = 5.0, tmax: float = 20.0, rain: float = 1.0
) -> None:
    d = start
    while d <= end:
        db.add(
            WeatherDaily(
                location="kumluca",
                day=d,
                tmax=Decimal(str(tmax)),
                tmin=Decimal(str(tmin)),
                precipitation=Decimal(str(rain)),
                et0=Decimal(1),
                source="t",
            )
        )
        d += timedelta(days=1)
    db.flush()


def test_season_features_and_weather_factor(db: Session) -> None:
    weather(db, date(2019, 10, 1), date(2022, 3, 31))
    # Two frost nights in the 2021/22 winter (fruit of marketing year 2021), three hot flowering days.
    for d in (date(2022, 1, 20), date(2022, 1, 24)):
        db.get(WeatherDaily, ("kumluca", d)).tmin = Decimal("-1.5")  # type: ignore[union-attr]
    for d in (date(2021, 4, 20), date(2021, 5, 2), date(2021, 5, 3)):
        db.get(WeatherDaily, ("kumluca", d)).tmax = Decimal(36)  # type: ignore[union-attr]
    db.flush()
    [f] = season_features(db, "kumluca", [2021], reference_years=range(2020, 2022))
    assert (f.frost_days, f.min_tmin, f.flower_heat_days, f.complete) == (2, Decimal("-1.5"), 3, True)
    # 1 mm/day; the reference years average 365.5 days (2019/20 has 29 Feb) -> ratio 365/365.5.
    assert f.rain_mm == Decimal(365) and f.rain_ratio == Decimal("0.999")
    assert weather_factor(f) == pytest.approx(1 - 0.02 * 2 - 0.04 * 3 + 0.10 * (0.999 - 1))
    assert weather_factor(f, WeatherRule(frost_per_day=1)) == 0.6  # clipped at the floor
    [g] = season_features(db, "kumluca", [2022], reference_years=range(2020, 2022))
    assert not g.complete  # the 2022/23 winter is not in the data


@pytest.mark.parametrize(
    ("day", "column"),
    [
        (date(2022, 1, 20), "tmin"),  # frost window needs Tmin
        (date(2021, 5, 2), "tmax"),  # flowering window needs Tmax
        (date(2021, 8, 15), "precipitation"),  # rain window needs rain
    ],
)
def test_a_day_without_its_measurement_makes_the_season_incomplete(
    db: Session, day: date, column: str
) -> None:
    weather(db, date(2019, 10, 1), date(2022, 3, 31))
    [before] = season_features(db, "kumluca", [2021], reference_years=range(2020, 2022))
    assert before.complete
    row = db.get(WeatherDaily, ("kumluca", day))
    assert row is not None
    setattr(row, column, None)  # the row exists, the measurement does not
    db.flush()
    [f] = season_features(db, "kumluca", [2021], reference_years=range(2020, 2022))
    assert not f.complete


def test_measurements_missing_everywhere_are_not_a_neutral_season(db: Session) -> None:
    """Every needed day present but empty: the review's case (complete, no frost, factor 1.0)."""
    weather(db, date(2019, 10, 1), date(2022, 3, 31))
    for row in db.query(WeatherDaily).filter(WeatherDaily.day >= date(2020, 10, 1)):
        row.tmax = row.tmin = row.precipitation = None
    db.flush()
    [f] = season_features(db, "kumluca", [2021], reference_years=range(2020, 2022))
    assert not f.complete


def test_rain_normal_uses_only_reference_years_with_every_rain_value(db: Session) -> None:
    weather(db, date(2019, 10, 1), date(2022, 3, 31))
    [f] = season_features(db, "kumluca", [2021], reference_years=range(2020, 2022))
    assert f.rain_ratio == Decimal("0.999")  # normal = mean of 366 (2019/20) and 365 (2020/21)
    # The 2019/20 rain year gets a day without rain: it leaves the normal instead of counting as 365 mm.
    db.get(WeatherDaily, ("kumluca", date(2019, 12, 1))).precipitation = None  # type: ignore[union-attr]
    db.flush()
    [f] = season_features(db, "kumluca", [2021], reference_years=range(2020, 2022))
    assert f.rain_ratio == Decimal("1.000") and f.complete


def test_baseline_scores_by_split() -> None:
    def pt(week: date, real: str, in_season: bool = True) -> WeekPoint:
        return WeekPoint(week, Decimal(real), Decimal(real), Decimal(50_000), 5, in_season, False)

    mon = date(2023, 1, 2)
    points = [pt(mon, "10"), pt(mon + timedelta(weeks=1), "12"), pt(mon + timedelta(weeks=52), "15")]
    points.append(pt(mon + timedelta(weeks=53), "18"))
    assert same_week_last_year(points) == {
        mon + timedelta(weeks=52): Decimal(10),
        mon + timedelta(weeks=53): Decimal(12),
    }
    scores = {(s.model, s.split): s for s in score("X", points)}
    last = scores[("last_week", "validation")]  # 2024: predicted 15 for 18
    assert (last.n, last.mae, last.mape) == (1, 3.0, pytest.approx(100 * 3 / 18))
    assert scores[("same_week_last_year", "validation")].mae == pytest.approx((5 + 6) / 2)
    assert scores[("last_week", "test")].n == 0 and scores[("last_week", "test")].mae is None


def test_baseline_common_weeks_use_only_the_intersection_and_report_coverage() -> None:
    def pt(week: date, real: str) -> WeekPoint:
        return WeekPoint(week, Decimal(real), Decimal(real), Decimal(50_000), 5, True, False)

    # 2023: a 3-week season. 2024 (validation): a 4-week season starting a week later in the year.
    mon = date(2023, 1, 2)
    a = [pt(mon + timedelta(weeks=i), str(10 + i)) for i in range(3)]
    b = [pt(mon + timedelta(weeks=53 + i), str(20 + 2 * i)) for i in range(4)]
    # 2024 weeks: W53 (=2024-01-08) .. W56. last_week covers W54..W56 (W53 follows a gap: W52 is off).
    # same_week_last_year (52 weeks back, else 51 or 53) covers W53 (W1), W54 (W2), and W55 via 53 back
    # (W2); W56 has nothing in 2023 within ±1 week of W4.
    [val] = [c for c in score_common("X", a + b) if c.split == "validation"]
    assert val.weeks == 4
    assert val.coverage == {"last_week": 75.0, "same_week_last_year": 75.0}
    assert val.n_common == 2  # W54 and W55 only
    # W54 (22): last week 20, last year W2 = 12 -> errors 2 and 10.
    # W55 (24): last week 22, last year (W55 - 52 = W3 off, -51 = W4 off, -53 = W2) = 12 -> 2 and 12.
    assert val.mae == {"last_week": 2.0, "same_week_last_year": 11.0}
    assert val.mape["last_week"] == pytest.approx(100 * (2 / 22 + 2 / 24) / 2)
    assert val.mape["same_week_last_year"] == pytest.approx(100 * (10 / 22 + 12 / 24) / 2)
    # On their own weeks the two models are scored on different rows.
    own = {s.model: s for s in score("X", a + b) if s.split == "validation"}
    assert own["last_week"].n == own["same_week_last_year"].n == 3
    [test] = [c for c in score_common("X", a + b) if c.split == "test"]
    assert (test.weeks, test.n_common, test.mae["last_week"]) == (0, 0, None)
    assert test.coverage == {"last_week": 0.0, "same_week_last_year": 0.0}


def test_build_all_writes_csv_and_cards(market: Session, tmp_path: Path) -> None:
    weather(market, date(2020, 10, 1), date(2022, 3, 31))
    crops = [
        CropSeries(
            "BLOOD_ORANGE",
            "Kan portakalı · Moro",
            MarketSeriesSpec(products=("PORTAKAL",)),
            note="Kan portakalı için ulusal portakal fiyatı kullanılıyor.",
        )
    ]
    built = build_all(
        market,
        tmp_path,
        crops,
        PriceSourceSpec(base_month=date(2024, 2, 1)),
        WeatherRule(),
        weather_years=range(2021, 2022),
    )
    names = {d.name for d in built}
    assert names == {
        "prices_daily",
        "prices_weekly_real",
        "weather_daily",
        "season_features",
        "antalya_hal_daily",
        "yield_annual",
    }
    for name in names:
        assert (tmp_path / f"{name}.csv").is_file() and (tmp_path / f"{name}.md").is_file()
    weekly = (tmp_path / "prices_weekly_real.csv").read_text(encoding="utf-8").splitlines()
    assert weekly[0].startswith("crop,week,nominal_tl_per_kg,real_tl_per_kg")
    assert len(weekly) == 4  # header + 3 weeks
    card = (tmp_path / "prices_weekly_real.md").read_text(encoding="utf-8")
    assert "Satır:** 3" in card and "2024-01-22 → 2024-03-04" in card
    # The card says which market the crop's prices stand for, with the scenario's note.
    assert (
        "`BLOOD_ORANGE` (Kan portakalı · Moro): hal.gov.tr ulusal ortalaması: PORTAKAL (tüm çeşitler). "
        "Kan portakalı için ulusal portakal fiyatı kullanılıyor." in card
    )
    # A filled-in yield file is kept on the next build.
    (tmp_path / "yield_annual.csv").write_text("year\n2020\n", encoding="utf-8")
    build_all(
        market,
        tmp_path,
        crops,
        PriceSourceSpec(base_month=date(2024, 2, 1)),
        WeatherRule(),
        weather_years=range(2021, 2022),
    )
    assert (tmp_path / "yield_annual.csv").read_text(encoding="utf-8") == "year\n2020\n"


def _antalya(day: date, product: str, unit: str) -> MarketPrice:
    return MarketPrice(
        source="antalya",
        trade_date=day,
        product=product,
        variety="",
        kind="unknown",
        unit=unit,
        low_price=Decimal(10),
        high_price=Decimal(20),
        raw_file=f"{day}.pdf",
    )


def test_antalya_export_carries_the_unit_and_the_card_lists_the_units(db: Session) -> None:
    db.add_all([_antalya(date(2026, 8, 3), "LİMON", "Kg"), _antalya(date(2026, 8, 4), "LİMON", "Kg")])
    db.flush()
    ds = antalya_hal_daily(db)
    assert [r["unit"] for r in ds.rows] == ["Kg", "Kg"] and ds.rows[0]["mid_tl"] == Decimal(15)
    assert list(ds.columns)[:3] == ["day", "product", "unit"]
    assert "Birim: yalnızca Kg (2 satır); bütün fiyatlar TL/kg." in ds.card()
    # Rows priced per piece or bunch: the card lists every unit and says prices are per `unit`.
    db.add_all([_antalya(date(2026, 8, 4), "MAYDANOZ", "Bağ"), _antalya(date(2026, 8, 5), "AYVA", "Adet")])
    db.flush()
    card = antalya_hal_daily(db).card()
    assert "Birimler: Adet (1 satır), Bağ (1 satır), Kg (2 satır)." in card
    assert "yalnızca Kg" not in card and "`unit = Kg` satırlarını süzün" in card
    assert "En düşük, nominal TL / `unit`" in card


# ---------------------------------------------------------------------------- outliers are as-of


def test_outlier_flags_never_depend_on_later_prices() -> None:
    rng = random.Random(7)
    start, points = date(2023, 9, 1), []
    for i in range(200):
        if rng.random() < 0.7:  # trading days with gaps
            level = Decimal(3) if i < 120 else Decimal(16)  # a genuine level shift
            spike = Decimal(rng.choice([1, 1, 1, 1, 1, 1, 8, Decimal("0.1")]))
            points.append((start + timedelta(days=i), level * spike))
    full = {i for i, _ in find_outliers(points)}
    assert full  # the series does have outliers
    for k in range(len(points) + 1):
        assert {i for i, _ in find_outliers(points[:k])} == {i for i in full if i < k}


def test_later_prices_do_not_change_a_past_week(db: Session) -> None:
    """A spike at the end of what is known stays excluded when later days show the same level."""
    db.add_all(CpiMonthly(month=date(2024, m, 1), index=Decimal(100), source="t") for m in (1, 2, 3))
    known_until = date(2024, 1, 21)  # a Sunday
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(21)]
    db.add_all(price(d, "NAR", "NAR", "11" if d == known_until else "2", 30_000) for d in days)
    db.flush()
    spec = MarketSeriesSpec(products=("NAR",))

    def weeks() -> list[WeekPoint]:
        run_check(db)
        points = weekly_real_prices(db, spec, base_month=date(2024, 1, 1), min_weekly_volume_t=Decimal(20))
        return [p for p in points if p.week + timedelta(days=6) <= known_until]

    before = weeks()
    later = [known_until + timedelta(days=i) for i in range(1, 30)]
    db.add_all(price(d, "NAR", "NAR", "11", 30_000) for d in later)  # the new level holds
    db.flush()
    assert weeks() == before
    assert before[-1].nominal == Decimal(2)  # the 11 TL day was excluded as of its week
