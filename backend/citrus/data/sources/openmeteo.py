"""Open-Meteo Historical Weather API (ERA5 / ERA5-Land reanalysis). Data: CC BY 4.0,
"Weather data by Open-Meteo.com". Free tier for non-commercial use, no API key."""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from citrus.data.http import PoliteClient, SourceError

SOURCE = "openmeteo"
URL = "https://archive-api.open-meteo.com/v1/archive"
DAILY = ("temperature_2m_max", "temperature_2m_min", "precipitation_sum", "et0_fao_evapotranspiration")
FIRST_DAY = date(1980, 1, 1)
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0), ERA5/ERA5-Land reanalysis"

# Orchard locations (lat, lon). Kumluca is the scenario orchard; Finike is the reference citrus area.
LOCATIONS: dict[str, tuple[float, float]] = {
    "kumluca": (36.37, 30.29),
    "finike": (36.30, 30.15),
}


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
