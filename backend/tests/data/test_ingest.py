"""Raw cache -> Postgres: idempotent ingest, validation issues and the check report."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from citrus.data.check import run_check
from citrus.data.ingest import ingest_cpi, ingest_halgov, ingest_weather, ingest_weather_hourly
from citrus.data.store import RawStore
from citrus.db.models import CpiMonthly, DataFile, DataIssue, MarketPrice, WeatherDaily, WeatherHourly
from tests.data_fixtures import halgov_bulletin, openmeteo_hourly_json, openmeteo_json, tcmb_page


def quiet(_: str) -> None:
    pass


def issues(db: Session) -> dict[str, int]:
    return {rule: n for rule, n in db.execute(select(DataIssue.rule, func.count()).group_by(DataIssue.rule))}


def test_halgov_ingest_validates_rows_and_is_idempotent(db: Session, tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    rows = [
        ("PORTAKAL", "FİNİKE", "Geleneksel(Konvansiyonel)", "1,54", "452361", "Kg"),
        ("PORTAKAL", "FİNİKE", "Geleneksel(Konvansiyonel)", "1,60", "100", "Kg"),  # duplicate
        ("PORTAKAL", "DİĞER", "Geleneksel(Konvansiyonel)", "0,00", "100", "Kg"),  # no price
        ("NAR", "NAR", "Geleneksel(Konvansiyonel)", "2,41", "0", "Kg"),  # no volume
        ("LİMON", "ENTER", "Geleneksel(Konvansiyonel)", "2,98", "12", "Adet"),  # not per kg
        ("MANDALİNA", "DİĞER", "İyi Tarım", "2,31", "1884943", "Kg"),
    ]
    store.write("halgov", "2020-01-15.xls", halgov_bulletin(date(2020, 1, 15), rows))
    store.write("halgov", "2014-01-15.xls", halgov_bulletin(date(2014, 1, 15), rows=[]))

    r = ingest_halgov(db, store, quiet)
    assert (r.files, r.rows, r.failed) == (2, 2, [])
    prices = db.execute(
        select(MarketPrice.trade_date, MarketPrice.product, MarketPrice.kind, MarketPrice.avg_price)
    ).all()
    assert sorted(prices) == [
        (date(2020, 1, 14), "MANDALİNA", "good_practice", Decimal("2.3100")),
        (date(2020, 1, 14), "PORTAKAL", "conventional", Decimal("1.5400")),
    ]
    assert issues(db) == {"duplicate_row": 1, "non_positive_price": 1, "zero_volume": 1, "unit_not_kg": 1}
    assert db.get(DataFile, ("halgov", "2014-01-15.xls")).status == "empty"  # type: ignore[union-attr]

    again = ingest_halgov(db, store, quiet)
    assert (again.files, again.unchanged) == (0, 2)
    assert db.scalar(select(func.count()).select_from(MarketPrice)) == 2
    assert sum(issues(db).values()) == 4


def test_halgov_ingest_replaces_a_changed_file_and_records_failures(db: Session, tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    store.write("halgov", "2020-01-15.xls", halgov_bulletin(date(2020, 1, 15)))
    ingest_halgov(db, store, quiet)
    before = db.scalar(select(func.count()).select_from(MarketPrice))
    one_row = [("NAR", "NAR", "Geleneksel(Konvansiyonel)", "2,41", "10", "Kg")]
    store.write("halgov", "2020-01-15.xls", halgov_bulletin(date(2020, 1, 15), one_row))
    assert ingest_halgov(db, store, quiet).files == 1
    assert before == 6 and db.scalar(select(func.count()).select_from(MarketPrice)) == 1

    store.write("halgov", "2020-01-16.xls", halgov_bulletin(date(2020, 1, 20)))  # wrong day inside
    store.write("halgov", "2020-01-17.xls", b"garbage")
    r = ingest_halgov(db, store, quiet)
    assert len(r.failed) == 2
    assert issues(db)["unparsable"] == 2
    report = run_check(db)
    assert any("could not be parsed" in c for c in report.critical)


def test_weather_and_cpi_ingest(db: Session, tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    store.write(
        "openmeteo", "kumluca.json", openmeteo_json(date(2022, 1, 20), [14.5, 3.0, None], [-0.5, 5.0, 1.0])
    )
    r = ingest_weather(db, store, quiet)
    assert r.rows == 2  # the tmin > tmax day is rejected
    assert issues(db) == {"tmin_above_tmax": 1, "missing_value": 1}
    assert db.get(WeatherDaily, ("kumluca", date(2022, 1, 20))).tmin == Decimal("-0.50")  # type: ignore[union-attr]

    store.write("tcmb", "tufe.html", tcmb_page([("02-2020", "12", "1.00"), ("01-2020", "12", "2.00")]))
    assert ingest_cpi(db, store, quiet).rows == 2
    assert db.get(CpiMonthly, date(2020, 2, 1)).index == Decimal("101.0000")  # type: ignore[union-attr]


def test_hourly_weather_ingest_replaces_one_year(db: Session, tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    temps = [-2.0, 99.0, None, 3.5]
    store.write(
        "openmeteo_hourly",
        "kumluca-2022.json",
        openmeteo_hourly_json(datetime(2022, 1, 20), temps, [0, 0, 0, -1]),
    )
    r = ingest_weather_hourly(db, store, quiet)
    assert r.rows == 1  # 99 degC and negative rain are rejected, the empty hour is skipped
    assert issues(db) == {"implausible_temperature": 1, "negative_precipitation": 1}
    row = db.get(WeatherHourly, ("kumluca", datetime(2022, 1, 20, 0)))
    assert row is not None and row.temperature == Decimal("-2.00")
    store.write(
        "openmeteo_hourly", "kumluca-2022.json", openmeteo_hourly_json(datetime(2022, 1, 20), [1.0, 2.0])
    )
    assert ingest_weather_hourly(db, store, quiet).rows == 2
    assert db.scalar(select(func.count()).select_from(WeatherHourly)) == 2
    report = run_check(db)
    assert any(c.source == "openmeteo_hourly:kumluca" for c in report.sources)


def test_check_marks_outliers_and_reports_coverage(db: Session, tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    start = date(2020, 1, 2)
    for i in range(8):
        day = start + timedelta(days=i)
        price = "50,00" if i == 4 else "2,00"  # one 25x spike
        store.write(
            "halgov",
            f"{day.isoformat()}.xls",
            halgov_bulletin(day, [("NAR", "NAR", "Geleneksel(Konvansiyonel)", price, "1000", "Kg")]),
        )
    ingest_halgov(db, store, quiet)
    report = run_check(db)
    assert report.outliers == 1
    spike = db.scalar(select(MarketPrice).where(MarketPrice.avg_price == Decimal(50)))
    assert spike is not None and spike.excluded
    hal = next(c for c in report.sources if c.source == "halgov")
    assert (hal.first_day, hal.last_day, hal.days_with_data, hal.longest_gap_days) == (
        date(2020, 1, 1),
        date(2020, 1, 8),
        8,
        0,
    )
    assert any("CPI" in c for c in report.critical)  # prices without an index are not usable
    # Re-running does not double-count.
    assert run_check(db).outliers == 1
    assert issues(db)["outlier"] == 1
