"""Open-Meteo Historical Weather API (ERA5 / ERA5-Land reanalysis). Data: CC BY 4.0,
"Weather data by Open-Meteo.com". Free tier for non-commercial use, no API key."""

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from citrus.data.http import PoliteClient, SourceError

SOURCE = "openmeteo"
URL = "https://archive-api.open-meteo.com/v1/archive"
DAILY = ("temperature_2m_max", "temperature_2m_min", "precipitation_sum", "et0_fao_evapotranspiration")
FIRST_DAY = date(1980, 1, 1)
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0), ERA5/ERA5-Land reanalysis"

# Orchard locations (lat, lon). Kumluca is the scenario orchard; Finike is the reference citrus area.
# Mersin (Erdemli), Adana (Kozan) and Hatay (Dörtyol) are the main producing areas behind the national
# Hal price (M6.1 regional weather features).
LOCATIONS: dict[str, tuple[float, float]] = {
    "kumluca": (36.37, 30.29),
    "finike": (36.30, 30.15),
    "mersin": (36.61, 34.31),
    "adana": (37.45, 35.81),
    "hatay": (36.84, 36.22),
}
PRODUCING_REGIONS = ("kumluca", "mersin", "adana", "hatay")


@dataclass(frozen=True, slots=True)
class WeatherRow:
    day: date
    tmax: Decimal | None
    tmin: Decimal | None
    precipitation: Decimal | None
    et0: Decimal | None


def _dec(v: float | None) -> Decimal | None:
    return None if v is None else Decimal(str(v)).quantize(Decimal("0.01"))


def parse_daily(data: bytes) -> list[WeatherRow]:
    try:
        doc = json.loads(data)
        daily = doc["daily"]
        days = daily["time"]
        cols = [daily[name] for name in DAILY]
    except (ValueError, KeyError, TypeError) as exc:
        raise SourceError("Open-Meteo: unexpected response shape") from exc
    return [
        WeatherRow(
            day=date.fromisoformat(d),
            tmax=_dec(cols[0][i]),
            tmin=_dec(cols[1][i]),
            precipitation=_dec(cols[2][i]),
            et0=_dec(cols[3][i]),
        )
        for i, d in enumerate(days)
    ]


def fetch_daily(client: PoliteClient, location: str, start: date, end: date) -> bytes:
    if location not in LOCATIONS:
        raise SourceError(f"unknown location {location!r}; known: {', '.join(LOCATIONS)}")
    lat, lon = LOCATIONS[location]
    response = client.get(
        URL,
        params={
            "latitude": lat,
            "longitude": lon,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "daily": ",".join(DAILY),
            "timezone": "Europe/Istanbul",
        },
    )
    parse_daily(response.content)  # fail early on a bad answer
    return response.content


def file_name(location: str) -> str:
    return f"{location}.json"


# ---------------------------------------------------------------------------- hourly (M6.2)

# Hourly temperature and rain for the on-tree frost rule (ADR-0005). Fetched in UTC so that every
# hour exists exactly once (Turkey had DST until 2016); one file per location and calendar year.
HOURLY_SOURCE = "openmeteo_hourly"
HOURLY = ("temperature_2m", "precipitation")
HOURLY_FIRST_DAY = date(1990, 1, 1)


@dataclass(frozen=True, slots=True)
class HourRow:
    ts: datetime  # UTC, naive
    temperature: Decimal | None
    precipitation: Decimal | None


def parse_hourly(data: bytes) -> list[HourRow]:
    try:
        doc = json.loads(data)
        hourly = doc["hourly"]
        times = hourly["time"]
        cols = [hourly[name] for name in HOURLY]
    except (ValueError, KeyError, TypeError) as exc:
        raise SourceError("Open-Meteo: unexpected hourly response shape") from exc
    if doc.get("utc_offset_seconds", 0) != 0:
        raise SourceError("Open-Meteo: hourly data must be requested in UTC")
    return [
        HourRow(ts=datetime.fromisoformat(t), temperature=_dec(cols[0][i]), precipitation=_dec(cols[1][i]))
        for i, t in enumerate(times)
    ]


def fetch_hourly(client: PoliteClient, location: str, start: date, end: date) -> bytes:
    if location not in LOCATIONS:
        raise SourceError(f"unknown location {location!r}; known: {', '.join(LOCATIONS)}")
    lat, lon = LOCATIONS[location]
    response = client.get(
        URL,
        params={
            "latitude": lat,
            "longitude": lon,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "hourly": ",".join(HOURLY),
            "timezone": "GMT",
        },
    )
    parse_hourly(response.content)
    return response.content


def hourly_file_name(location: str, year: int) -> str:
    return f"{location}-{year}.json"


def hourly_days(data: bytes) -> set[date]:
    """Days the file already holds: at least one hour with a temperature (the archive's
    not-yet-available tail comes back as empty hours and does not count)."""
    return {r.ts.date() for r in parse_hourly(data) if r.temperature is not None}


# ---------------------------------------------------------------------------- merging a refresh


def _merge(
    section: str, columns: tuple[str, ...], old: bytes | None, new: bytes, start: date, end: date
) -> bytes:
    """`new` answers for `start..end` and replaces those entries of `old`; everything else in `old` is
    kept. An empty entry of `new` (the archive's not-yet-available tail) does not overwrite one with
    values, and entries of `new` outside the range are ignored. Raw JSON values are copied as-is."""
    if old is None:
        return new
    try:
        old_block = json.loads(old)[section]
        entries = {t: [old_block[c][i] for c in columns] for i, t in enumerate(old_block["time"])}
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise SourceError("Open-Meteo: the cached file has an unexpected shape") from exc
    new_doc = json.loads(new)
    block = new_doc[section]
    for i, t in enumerate(block["time"]):
        values = [block[c][i] for c in columns]
        if not start <= date.fromisoformat(t[:10]) <= end:
            continue
        if any(v is not None for v in values) or t not in entries:
            entries[t] = values
    times = sorted(entries)
    new_doc[section] = {"time": times, **{c: [entries[t][j] for t in times] for j, c in enumerate(columns)}}
    return json.dumps(new_doc, separators=(",", ":")).encode()


def merge_daily(old: bytes | None, new: bytes, start: date, end: date) -> bytes:
    """One location's cached daily series with a fresh answer for `start..end` merged in."""
    parse_daily(new)
    return _merge("daily", DAILY, old, new, start, end)


def merge_hourly(old: bytes | None, new: bytes, start: date, end: date) -> bytes:
    """One location-year's cached hours with a fresh answer for the days `start..end` merged in."""
    parse_hourly(new)
    return _merge("hourly", HOURLY, old, new, start, end)
