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
    """Bulletins for trade days `start..end` (each bulletin is dated the day after its trades). A
    failed day is reported in `failed` and not cached, so the next run tries it again. A bulletin
    without citrus rows is saved like any other (the site publishes one every day)."""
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
            if parsed.bulletin_date != bulletin_day:
                # Never cache it: a cached file is not fetched again, so a rerun could not repair it.
                raise SourceError(f"the export holds bulletin {parsed.bulletin_date}")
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


def _open_meteo_end(end: date | None, today: date) -> date:
    last = today - timedelta(days=OPEN_METEO_DELAY_DAYS)
    return last if end is None else min(end, last)


def fetch_weather(
    store: RawStore,
    client: PoliteClient,
    location: str,
    start: date,
    end: date | None = None,
    *,
    today: date,
) -> FetchResult:
    """Days `start..end` for one location in a single request, merged into the location's cached
    file by day: the range is refreshed, days outside it are kept."""
    a, b = max(start, openmeteo.FIRST_DAY), _open_meteo_end(end, today)
    if a > b:
        return FetchResult()
    data = openmeteo.fetch_daily(client, location, a, b)
    name = openmeteo.file_name(location)
    merged = openmeteo.merge_daily(store.load(openmeteo.SOURCE, name), data, a, b)
    store.write(openmeteo.SOURCE, name, merged, url=openmeteo.URL, start=a.isoformat(), end=b.isoformat())
    return FetchResult(saved=1)


def fetch_weather_hourly(
    store: RawStore,
    client: PoliteClient,
    location: str,
    start: date,
    end: date | None = None,
    *,
    today: date,
    refresh: bool = False,
    log: Log = print,
) -> FetchResult:
    """One file per calendar year. Without `refresh`, only the days of `start..end` a year's file
    does not hold yet are fetched (one request from the first to the last missing day); with it, the
    whole range is fetched again. Either way the answer is merged into the file by hour."""
    result = FetchResult()
    first, end = max(start, openmeteo.HOURLY_FIRST_DAY), _open_meteo_end(end, today)
    for year in range(first.year, end.year + 1):
        name = openmeteo.hourly_file_name(location, year)
        a, b = max(first, date(year, 1, 1)), min(end, date(year, 12, 31))
        old = store.load(openmeteo.HOURLY_SOURCE, name)
        if old is not None and not refresh:
            try:
                held = openmeteo.hourly_days(old)
            except SourceError:
                held = set()  # unreadable cache: fetch the range again
            gap = [d for d in _days(a, b) if d not in held]
            if not gap:
                result.skipped += 1
                continue
            a, b = gap[0], gap[-1]
        try:
            data = openmeteo.fetch_hourly(client, location, a, b)
            merged = openmeteo.merge_hourly(old, data, a, b)
        except SourceError as exc:
            result.failed.append(f"{location} {year}: {exc}")
            log(f"  {location} {year}: {exc}")
            continue
        store.write(
            openmeteo.HOURLY_SOURCE,
            name,
            merged,
            compress=True,
            url=openmeteo.URL,
            start=a.isoformat(),
            end=b.isoformat(),
        )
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
