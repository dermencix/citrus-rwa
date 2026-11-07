"""Download raw files into the cache. Incremental: files already saved are never fetched again, and
days a source has no file for are remembered (re-checked only while recent)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from citrus.data.http import PoliteClient, SourceError
from citrus.data.sources import antalya, ecb, halgov, openmeteo, tcmb, usda_psd
from citrus.data.store import RawStore

Log = Callable[[str], None]

MAX_CONSECUTIVE_FAILURES = 5
RECHECK_MISSING_DAYS = 3  # a missing bulletin may still appear for a few days
OPEN_METEO_DELAY_DAYS = 6  # the archive lags real time by about five days


@dataclass
class FetchResult:
    saved: int = 0
    skipped: int = 0
    missing: int = 0
    failed: list[str] = field(default_factory=list)

    def summary(self) -> str:
        text = f"{self.saved} saved, {self.skipped} already cached, {self.missing} without data"
        return text + (f", {len(self.failed)} failed" if self.failed else "")


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def fetch_halgov(
    store: RawStore, client: PoliteClient, start: date, end: date, *, today: date, log: Log = print
) -> FetchResult:
    """Bulletins for trade days `start..end` (each bulletin is dated the day after its trades)."""
    result = FetchResult()
    fetcher = halgov.HalgovFetcher(client)
    start = max(start, halgov.FIRST_DAY)
    end = min(end, today - timedelta(days=1))
    consecutive = 0
    for trade_day in _days(start, end):
        bulletin_day = trade_day + timedelta(days=1)
        name = halgov.file_name(bulletin_day)
        if store.has(halgov.SOURCE, name):
            result.skipped += 1
            continue
        try:
            data = fetcher.bulletin(bulletin_day)
            parsed = halgov.parse_bulletin(data)
        except SourceError as exc:
            result.failed.append(f"{bulletin_day}: {exc}")
            log(f"  {bulletin_day}: {exc}")
            consecutive += 1
            if consecutive >= MAX_CONSECUTIVE_FAILURES:
                raise SourceError(f"hal.gov.tr: {consecutive} failures in a row, stopping") from exc
            continue
        consecutive = 0
        store.write(halgov.SOURCE, name, data, compress=True, url=halgov.URL, rows=len(parsed.rows))
        result.saved += 1
        if result.saved % 50 == 0:
            log(f"  hal.gov.tr: {result.saved} bulletins saved (last {bulletin_day})")
    return result


def fetch_antalya(
    store: RawStore, client: PoliteClient, start: date, end: date, *, today: date, log: Log = print
) -> FetchResult:
    result = FetchResult()
    known_missing = store.missing(antalya.SOURCE)
    start = max(start, antalya.FIRST_DAY)
    end = min(end, today)
    for day in _days(start, end):
        name = antalya.file_name(day)
        if store.has(antalya.SOURCE, name):
            result.skipped += 1
            continue
        if name in known_missing and (today - day).days > RECHECK_MISSING_DAYS:
            result.missing += 1
            continue
        try:
            pdf = antalya.fetch_pdf(client, day)
        except SourceError as exc:
            result.failed.append(f"{day}: {exc}")
            log(f"  {day}: {exc}")
            continue
        if pdf is None:
            store.mark_missing(antalya.SOURCE, name)
            result.missing += 1
            continue
        store.write(antalya.SOURCE, name, pdf, url=antalya.ENDPOINT)
        result.saved += 1
    return result


def fetch_weather(
    store: RawStore, client: PoliteClient, location: str, start: date, *, today: date
) -> FetchResult:
    """The whole daily series for one location in a single request (overwrites the cached file)."""
    end = today - timedelta(days=OPEN_METEO_DELAY_DAYS)
    data = openmeteo.fetch_daily(client, location, max(start, openmeteo.FIRST_DAY), end)
    store.write(openmeteo.SOURCE, openmeteo.file_name(location), data, url=openmeteo.URL, end=end.isoformat())
    return FetchResult(saved=1)


def fetch_weather_hourly(
    store: RawStore, client: PoliteClient, location: str, start: date, *, today: date, log: Log = print
) -> FetchResult:
    """One file per calendar year. Past years are fetched once; the current year is refreshed."""
    result = FetchResult()
    end = today - timedelta(days=OPEN_METEO_DELAY_DAYS)
    first = max(start, openmeteo.HOURLY_FIRST_DAY)
    for year in range(first.year, end.year + 1):
        name = openmeteo.hourly_file_name(location, year)
        if year < end.year and store.has(openmeteo.HOURLY_SOURCE, name):
            result.skipped += 1
            continue
        a, b = max(first, date(year, 1, 1)), min(end, date(year, 12, 31))
        try:
            data = openmeteo.fetch_hourly(client, location, a, b)
        except SourceError as exc:
            result.failed.append(f"{location} {year}: {exc}")
            log(f"  {location} {year}: {exc}")
            continue
        store.write(openmeteo.HOURLY_SOURCE, name, data, compress=True, url=openmeteo.URL, end=b.isoformat())
        result.saved += 1
    return result


def fetch_cpi(store: RawStore, client: PoliteClient) -> FetchResult:
    data = tcmb.fetch(client)
    store.write(tcmb.SOURCE, tcmb.FILE_NAME, data, url=tcmb.URL)
    return FetchResult(saved=1)


def fetch_fx(store: RawStore, client: PoliteClient) -> FetchResult:
    """The ECB's full history in one request (overwrites the cached file)."""
    store.write(ecb.SOURCE, ecb.FILE_NAME, ecb.fetch(client), url=ecb.URL)
    return FetchResult(saved=1)


def fetch_supply(store: RawStore, client: PoliteClient) -> FetchResult:
    """USDA PSD fruits and vegetables in one request (overwrites the cached file)."""
    store.write(usda_psd.SOURCE, usda_psd.FILE_NAME, usda_psd.fetch(client), url=usda_psd.URL)
    return FetchResult(saved=1)
