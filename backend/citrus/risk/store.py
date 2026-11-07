"""The only module of `citrus.risk` that reads the database."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.db.models import WeatherDaily, WeatherHourly
from citrus.risk.weather import Archive, build_archive


class RiskDataError(RuntimeError):
    """Hourly or daily weather for the location is missing."""


def load_archive(s: Session, location: str) -> Archive:
    rain = {
        d: (None if p is None else float(p))
        for d, p in s.execute(
            select(WeatherDaily.day, WeatherDaily.precipitation).where(WeatherDaily.location == location)
        )
    }
    hourly = [
        (ts, None if t is None else float(t))
        for ts, t in s.execute(
            select(WeatherHourly.ts, WeatherHourly.temperature).where(WeatherHourly.location == location)
        )
    ]
    if not rain or not hourly:
        raise RiskDataError(
            f"no daily or hourly weather for {location!r}; run `citrus data fetch weather weather-hourly` "
            "and `citrus data ingest`"
        )
    return build_archive(location, rain, hourly)
