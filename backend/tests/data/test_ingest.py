"""Raw cache -> Postgres: idempotent ingest, validation issues and the check report."""

from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from citrus.data import fetch
from citrus.data.check import run_check
from citrus.data.http import PoliteClient
from citrus.data.ingest import ingest_cpi, ingest_halgov, ingest_weather, ingest_weather_hourly
from citrus.data.sources import openmeteo
from citrus.data.store import RawStore
from citrus.db.models import CpiMonthly, DataFile, DataIssue, MarketPrice, WeatherDaily, WeatherHourly
from tests.data_fixtures import (
    FakeResponse,
    FakeSession,
    halgov_bulletin,
    openmeteo_hourly_json,
    openmeteo_json,
    tcmb_page,
)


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


# ---------------------------------------------------------------------------- weather refresh by range


class _NoWait:
    now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def __call__(self) -> float:
        return self.now


def _client(handler: Any) -> tuple[PoliteClient, FakeSession]:
    session, clock = FakeSession(handler), _NoWait()
    return PoliteClient(session=session, delay=1.0, timeout=5, sleep=clock.sleep, clock=clock), session


def _range(kwargs: dict[str, Any]) -> tuple[date, date]:
    p = kwargs["params"]
    return date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"])


def daily_archive(tmax: Callable[[date], float]) -> Any:
    """Open-Meteo's daily answer for whatever range is asked; tmin is always 0."""

    def handle(method: str, url: str, kwargs: dict[str, Any]) -> FakeResponse:
        a, b = _range(kwargs)
        days = [a + timedelta(days=i) for i in range((b - a).days + 1)]
        return FakeResponse(openmeteo_json(a, [tmax(d) for d in days], [0.0] * len(days)))

    return handle


def test_daily_weather_refresh_keeps_days_outside_the_range(db: Session, tmp_path: Path) -> None:
    store, today = RawStore(tmp_path), date(2026, 11, 20)
    first, last = date(2022, 1, 1), date(2022, 1, 10)
    client, _ = _client(daily_archive(lambda d: 10.0 + d.day))
    fetch.fetch_weather(store, client, "kumluca", first, last, today=today)
    assert ingest_weather(db, store, quiet).rows == 10

    # Days 5 and 6 are corrected at the source; only they are fetched again.
    fixed = {date(2022, 1, 5), date(2022, 1, 6)}
    client, session = _client(daily_archive(lambda d: 30.0 if d in fixed else -99.0))
    fetch.fetch_weather(store, client, "kumluca", date(2022, 1, 5), date(2022, 1, 6), today=today)
    assert [_range(c[2]) for c in session.calls] == [(date(2022, 1, 5), date(2022, 1, 6))]

    raw = store.load("openmeteo", "kumluca.json")
    assert raw is not None
    in_file = {r.day: r.tmax for r in openmeteo.parse_daily(raw)}
    expected = {
        first + timedelta(days=i): Decimal(30) if first + timedelta(days=i) in fixed else Decimal(11 + i)
        for i in range(10)
    }
    assert in_file == expected
    assert ingest_weather(db, store, quiet).files == 1
    in_db = dict(db.execute(select(WeatherDaily.day, WeatherDaily.tmax)).all())
    assert in_db == expected


def test_daily_weather_ingest_of_a_partial_file_keeps_other_days(db: Session, tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    store.write("openmeteo", "kumluca.json", openmeteo_json(date(2022, 1, 1), [10, 11, 12], [0, 0, 0]))
    ingest_weather(db, store, quiet)
    store.write("openmeteo", "kumluca.json", openmeteo_json(date(2022, 1, 3), [20], [0]))
    ingest_weather(db, store, quiet)
    in_db = dict(db.execute(select(WeatherDaily.day, WeatherDaily.tmax)).all())
    assert in_db == {date(2022, 1, 1): 10, date(2022, 1, 2): 11, date(2022, 1, 3): 20}


def hourly_archive(temperature: float) -> Any:
    def handle(method: str, url: str, kwargs: dict[str, Any]) -> FakeResponse:
        a, b = _range(kwargs)
        hours = 24 * ((b - a).days + 1)
        return FakeResponse(openmeteo_hourly_json(datetime(a.year, a.month, a.day), [temperature] * hours))

    return handle


def test_hourly_weather_fills_the_missing_days_of_a_partial_year(db: Session, tmp_path: Path) -> None:
    store, today = RawStore(tmp_path), date(2026, 11, 20)
    # A first download covered 3-4 January and 6 January; 4 January was still the archive's empty tail.
    held = openmeteo_hourly_json(datetime(2022, 1, 3), [5.0] * 24 + [None] * 24)
    later = openmeteo_hourly_json(datetime(2022, 1, 6), [7.0] * 24)
    cached = openmeteo.merge_hourly(held, later, date(2022, 1, 6), date(2022, 1, 6))
    store.write("openmeteo_hourly", "kumluca-2022.json", cached, compress=True)
    assert openmeteo.hourly_days(cached) == {date(2022, 1, 3), date(2022, 1, 6)}

    client, session = _client(hourly_archive(20.0))
    r = fetch.fetch_weather_hourly(
        store, client, "kumluca", date(2022, 1, 1), date(2022, 1, 5), today=today, log=quiet
    )
    assert (r.saved, r.skipped, r.failed) == (1, 0, [])
    # One request from the first to the last missing day.
    assert [_range(c[2]) for c in session.calls] == [(date(2022, 1, 1), date(2022, 1, 5))]
    raw = store.load("openmeteo_hourly", "kumluca-2022.json")
    assert raw is not None
    per_day: dict[date, set[Decimal | None]] = {}
    for row in openmeteo.parse_hourly(raw):
        per_day.setdefault(row.ts.date(), set()).add(row.temperature)
    assert per_day == {
        **{date(2022, 1, d): {Decimal(20)} for d in range(1, 6)},
        date(2022, 1, 6): {Decimal(7)},  # outside the asked range: kept
    }

    # Complete now: a second run asks for nothing.
    again = fetch.fetch_weather_hourly(
        store, client, "kumluca", date(2022, 1, 1), date(2022, 1, 5), today=today, log=quiet
    )
    assert (again.saved, again.skipped) == (0, 1) and len(session.calls) == 1
    assert ingest_weather_hourly(db, store, quiet).rows == 6 * 24


def test_hourly_weather_keeps_db_hours_outside_the_file_span(db: Session, tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    store.write(
        "openmeteo_hourly", "kumluca-2022.json", openmeteo_hourly_json(datetime(2022, 1, 1), [1.0] * 48)
    )
    ingest_weather_hourly(db, store, quiet)
    store.write(
        "openmeteo_hourly", "kumluca-2022.json", openmeteo_hourly_json(datetime(2022, 1, 2), [2.0] * 24)
    )
    ingest_weather_hourly(db, store, quiet)
    temps = db.execute(select(WeatherHourly.temperature).order_by(WeatherHourly.ts)).scalars().all()
    assert temps == [Decimal(1)] * 24 + [Decimal(2)] * 24
