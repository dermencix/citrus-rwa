"""Raw cache -> Postgres. Each raw file is ingested as a unit and replaces whatever that file
produced before, so re-running is idempotent; files whose sha256 did not change are skipped.
Weather files replace only the days (hours) they span, never a location's whole series.

Validation is per row: a row that breaks a rule is recorded in `data_issues` and kept out of
`market_prices` / `weather_daily`. Cross-row checks (outliers) run in `citrus data check`.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from citrus.data.http import SourceError
from citrus.data.sources import antalya, ecb, halgov, openmeteo, tcmb, usda_psd
from citrus.data.store import RawStore, sha256
from citrus.db.models import (
    CpiMonthly,
    DataFile,
    DataIssue,
    FxDaily,
    MarketPrice,
    SupplyAnnual,
    WeatherDaily,
    WeatherHourly,
)

Log = Callable[[str], None]


@dataclass
class IngestResult:
    files: int = 0
    unchanged: int = 0
    rows: int = 0
    issues: int = 0
    failed: list[str] = field(default_factory=list)

    def summary(self) -> str:
        text = f"{self.files} file(s) ingested, {self.unchanged} unchanged, "
        text += f"{self.rows} row(s), {self.issues} issue(s)"
        return text + (f", {len(self.failed)} failed" if self.failed else "")


@dataclass
class _Issues:
    source: str
    raw_file: str
    items: list[dict[str, Any]] = field(default_factory=list)

    def add(self, rule: str, severity: str, day: date | None, **detail: Any) -> None:
        clean = {k: str(v) if isinstance(v, Decimal | date) else v for k, v in detail.items()}
        self.items.append(
            {
                "source": self.source,
                "raw_file": self.raw_file,
                "rule": rule,
                "severity": severity,
                "day": day,
                "detail": clean,
            }
        )


def _changed(s: Session, source: str, name: str, digest: str) -> bool:
    row = s.get(DataFile, (source, name))
    return row is None or row.sha256 != digest or row.status == "failed"


def _record_file(s: Session, source: str, name: str, digest: str, rows: int, status: str) -> None:
    row = s.get(DataFile, (source, name))
    if row is None:
        s.add(DataFile(source=source, name=name, sha256=digest, rows=rows, status=status))
    else:
        row.sha256, row.rows, row.status = digest, rows, status
    s.flush()


def _replace_issues(s: Session, source: str, name: str, issues: _Issues) -> None:
    s.execute(delete(DataIssue).where(DataIssue.source == source, DataIssue.raw_file == name))
    if issues.items:
        s.execute(insert(DataIssue), issues.items)


def _ingest_files(
    s: Session,
    source: str,
    paths: Iterable[Path],
    one: Callable[[Session, str, bytes, _Issues], int],
    log: Log,
) -> IngestResult:
    result = IngestResult()
    for path in paths:
        name = RawStore.logical_name(path)
        data = RawStore.read(path)
        digest = sha256(data)
        if not _changed(s, source, name, digest):
            result.unchanged += 1
            continue
        issues = _Issues(source, name)
        try:
            with s.begin_nested():
                rows = one(s, name, data, issues)
                _replace_issues(s, source, name, issues)
                _record_file(s, source, name, digest, rows, "ingested" if rows else "empty")
        except (SourceError, ValueError) as exc:
            failed = _Issues(source, name)
            failed.add("unparsable", "critical", None, error=str(exc))
            _replace_issues(s, source, name, failed)
            _record_file(s, source, name, digest, 0, "failed")
            result.failed.append(f"{name}: {exc}")
            log(f"  {source}/{name}: {exc}")
            continue
        result.files += 1
        result.rows += rows
        result.issues += len(issues.items)
    return result


# ---------------------------------------------------------------------------- hal.gov.tr


def _halgov_file(s: Session, name: str, data: bytes, issues: _Issues) -> int:
    bulletin = halgov.parse_bulletin(data)
    expected = date.fromisoformat(name.split(".")[0])
    if bulletin.bulletin_date != expected:
        raise SourceError(f"file is for {expected} but holds bulletin {bulletin.bulletin_date}")
    day = bulletin.trade_date
    s.execute(delete(MarketPrice).where(MarketPrice.source == halgov.SOURCE, MarketPrice.raw_file == name))
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for r in bulletin.rows:
        key = (r.product, r.variety, r.kind, r.unit)
        if r.unit != "Kg":
            issues.add("unit_not_kg", "info", day, product=r.product, variety=r.variety, unit=r.unit)
            continue
        if r.avg_price <= 0:
            issues.add(
                "non_positive_price", "warning", day, product=r.product, variety=r.variety, price=r.avg_price
            )
            continue
        if r.volume < 0:
            issues.add(
                "negative_volume", "warning", day, product=r.product, variety=r.variety, volume=r.volume
            )
            continue
        if r.volume == 0:
            issues.add("zero_volume", "info", day, product=r.product, variety=r.variety, price=r.avg_price)
            continue
        if key in seen:
            issues.add("duplicate_row", "warning", day, product=r.product, variety=r.variety, kind=r.kind)
            continue
        seen.add(key)
        rows.append(
            {
                "source": halgov.SOURCE,
                "trade_date": day,
                "product": r.product,
                "variety": r.variety,
                "kind": r.kind,
                "unit": r.unit,
                "avg_price": r.avg_price,
                "volume": r.volume,
                "excluded": False,
                "raw_file": name,
            }
        )
    if rows:
        s.execute(insert(MarketPrice), rows)
    return len(rows)


def ingest_halgov(s: Session, store: RawStore, log: Log = print) -> IngestResult:
    return _ingest_files(s, halgov.SOURCE, store.files(halgov.SOURCE, "*.xls"), _halgov_file, log)


# ---------------------------------------------------------------------------- Antalya


def _antalya_file(s: Session, name: str, data: bytes, issues: _Issues) -> int:
    day = date.fromisoformat(name.split(".")[0])
    text = antalya.pdf_text(data)
    parsed = antalya.parse_text(text)
    s.execute(delete(MarketPrice).where(MarketPrice.source == antalya.SOURCE, MarketPrice.raw_file == name))
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in parsed:
        if r.low <= 0 or r.high <= 0:
            issues.add("non_positive_price", "warning", day, product=r.product, low=r.low, high=r.high)
            continue
        if r.low > r.high:
            issues.add("low_above_high", "warning", day, product=r.product, low=r.low, high=r.high)
            continue
        if r.product in seen:
            issues.add("duplicate_row", "warning", day, product=r.product)
            continue
        seen.add(r.product)
        rows.append(
            {
                "source": antalya.SOURCE,
                "trade_date": day,
                "product": r.product,
                "variety": "",
                "kind": "unknown",
                "unit": r.unit,
                "low_price": r.low,
                "high_price": r.high,
                "excluded": False,
                "raw_file": name,
            }
        )
    if not rows:
        # A scanned bulletin has no text layer; nothing to read without OCR.
        issues.add("no_text_layer" if not text.strip() else "no_citrus_rows", "warning", day)
    else:
        s.execute(insert(MarketPrice), rows)
    return len(rows)


def ingest_antalya(s: Session, store: RawStore, log: Log = print) -> IngestResult:
    return _ingest_files(s, antalya.SOURCE, store.files(antalya.SOURCE, "*.pdf"), _antalya_file, log)


# ---------------------------------------------------------------------------- weather


def _weather_file(s: Session, name: str, data: bytes, issues: _Issues) -> int:
    location = name.split(".")[0]
    parsed = openmeteo.parse_daily(data)
    if not parsed:
        return 0
    # Replace only the days the file spans: days outside it stay (the file merges refreshes by day).
    s.execute(
        delete(WeatherDaily).where(
            WeatherDaily.location == location,
            WeatherDaily.day >= min(r.day for r in parsed),
            WeatherDaily.day <= max(r.day for r in parsed),
        )
    )
    rows: list[dict[str, Any]] = []
    for r in parsed:
        if r.tmax is not None and r.tmin is not None and r.tmin > r.tmax:
            issues.add("tmin_above_tmax", "warning", r.day, location=location, tmin=r.tmin, tmax=r.tmax)
            continue
        if r.precipitation is not None and r.precipitation < 0:
            issues.add("negative_precipitation", "warning", r.day, location=location)
            continue
        if r.tmax is None or r.tmin is None:
            issues.add("missing_value", "info", r.day, location=location)
        rows.append(
            {
                "location": location,
                "day": r.day,
                "tmax": r.tmax,
                "tmin": r.tmin,
                "precipitation": r.precipitation,
                "et0": r.et0,
                "source": openmeteo.SOURCE,
            }
        )
    for i in range(0, len(rows), 5_000):
        s.execute(insert(WeatherDaily), rows[i : i + 5_000])
    return len(rows)


def ingest_weather(s: Session, store: RawStore, log: Log = print) -> IngestResult:
    return _ingest_files(s, openmeteo.SOURCE, store.files(openmeteo.SOURCE, "*.json"), _weather_file, log)


def _hourly_file(s: Session, name: str, data: bytes, issues: _Issues) -> int:
    location, year = name.removesuffix(".json").rsplit("-", 1)
    parsed = openmeteo.parse_hourly(data)
    if not parsed:
        return 0
    # Replace only the hours of the file's year that the file spans; the rest stay.
    s.execute(
        delete(WeatherHourly).where(
            WeatherHourly.location == location,
            WeatherHourly.ts >= max(datetime(int(year), 1, 1), min(r.ts for r in parsed)),
            WeatherHourly.ts <= max(r.ts for r in parsed),
            WeatherHourly.ts < datetime(int(year) + 1, 1, 1),
        )
    )
    rows: list[dict[str, Any]] = []
    for r in parsed:
        if r.ts.year != int(year):
            issues.add("outside_file_year", "warning", r.ts.date(), location=location, ts=r.ts.isoformat())
            continue
        if r.precipitation is not None and r.precipitation < 0:
            issues.add("negative_precipitation", "warning", r.ts.date(), location=location)
            continue
        if r.temperature is not None and not (-40 <= r.temperature <= 55):
            issues.add("implausible_temperature", "warning", r.ts.date(), location=location, t=r.temperature)
            continue
        if r.temperature is None:
            continue  # the archive's not-yet-available tail
        rows.append(
            {
                "location": location,
                "ts": r.ts,
                "temperature": r.temperature,
                "precipitation": r.precipitation,
                "source": openmeteo.HOURLY_SOURCE,
            }
        )
    for i in range(0, len(rows), 5_000):
        s.execute(insert(WeatherHourly), rows[i : i + 5_000])
    return len(rows)


def ingest_weather_hourly(s: Session, store: RawStore, log: Log = print) -> IngestResult:
    files = store.files(openmeteo.HOURLY_SOURCE, "*.json")
    return _ingest_files(s, openmeteo.HOURLY_SOURCE, files, _hourly_file, log)


# ---------------------------------------------------------------------------- CPI


def _cpi_file(s: Session, name: str, data: bytes, issues: _Issues) -> int:
    changes = tcmb.parse_changes(data)
    index = tcmb.chain_index(changes)
    for month, diff in tcmb.annual_drift(changes, index):
        issues.add("cpi_annual_mismatch", "warning", month, difference_pp=diff)
    s.execute(delete(CpiMonthly))
    s.execute(
        insert(CpiMonthly),
        [{"month": m, "index": v, "source": tcmb.INDEX_SOURCE} for m, v in sorted(index.items())],
    )
    return len(index)


def ingest_cpi(s: Session, store: RawStore, log: Log = print) -> IngestResult:
    return _ingest_files(s, tcmb.SOURCE, store.files(tcmb.SOURCE, "*.html"), _cpi_file, log)


# ---------------------------------------------------------------------------- FX and supply (M6.1)


def _fx_file(s: Session, name: str, data: bytes, issues: _Issues) -> int:
    parsed = ecb.parse_zip(data)
    s.execute(delete(FxDaily))
    rows: list[dict[str, Any]] = []
    for r in parsed:
        if (r.eur_usd is not None and r.eur_usd <= 0) or (r.eur_try is not None and r.eur_try <= 0):
            issues.add("non_positive_rate", "warning", r.day, eur_usd=r.eur_usd, eur_try=r.eur_try)
            continue
        rows.append(
            {
                "day": r.day,
                "eur_usd": r.eur_usd,
                "eur_try": r.eur_try,
                "usd_try": r.usd_try,
                "source": ecb.SOURCE,
            }
        )
    for i in range(0, len(rows), 5_000):
        s.execute(insert(FxDaily), rows[i : i + 5_000])
    return len(rows)


def ingest_fx(s: Session, store: RawStore, log: Log = print) -> IngestResult:
    return _ingest_files(s, ecb.SOURCE, store.files(ecb.SOURCE, "*.zip"), _fx_file, log)


def _supply_file(s: Session, name: str, data: bytes, issues: _Issues) -> int:
    parsed = usda_psd.parse_zip(data)
    s.execute(delete(SupplyAnnual).where(SupplyAnnual.source == usda_psd.SOURCE))
    rows: list[dict[str, Any]] = []
    for r in parsed:
        if r.value_kt < 0:
            issues.add("negative_value", "warning", None, commodity=r.commodity, year=r.market_year)
            continue
        rows.append(
            {
                "source": usda_psd.SOURCE,
                "commodity": r.commodity,
                "market_year": r.market_year,
                "attribute": r.attribute,
                "value_kt": r.value_kt,
                "revised": r.revised,
            }
        )
    if rows:
        s.execute(insert(SupplyAnnual), rows)
    return len(rows)


def ingest_supply(s: Session, store: RawStore, log: Log = print) -> IngestResult:
    return _ingest_files(s, usda_psd.SOURCE, store.files(usda_psd.SOURCE, "*.zip"), _supply_file, log)


INGESTERS: dict[str, Callable[[Session, RawStore, Log], IngestResult]] = {
    halgov.SOURCE: ingest_halgov,
    antalya.SOURCE: ingest_antalya,
    openmeteo.SOURCE: ingest_weather,
    openmeteo.HOURLY_SOURCE: ingest_weather_hourly,
    tcmb.SOURCE: ingest_cpi,
    ecb.SOURCE: ingest_fx,
    usda_psd.SOURCE: ingest_supply,
}


def ingested_sources(s: Session) -> list[str]:
    return list(s.scalars(select(DataFile.source).distinct()))
