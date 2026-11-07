"""Synthetic weather for the risk rules: mild by default, with frost nights and rain where asked."""

from datetime import date, datetime, timedelta

import numpy as np

from citrus.risk.weather import Archive, build_archive


def arrays(
    n: int, *, frost: dict[int, float] | None = None, rain: dict[int, float] | None = None, years: int = 1
) -> tuple[np.ndarray, np.ndarray]:
    """(temps (Y, n, 24), rain (Y, n)): 10 degC days, `frost[i]` = the night minimum on day i."""
    temps = np.full((years, n, 24), 10.0)
    for i, low in (frost or {}).items():
        temps[:, i, 2:7] = low  # five cold hours
    r = np.zeros((years, n))
    for i, mm in (rain or {}).items():
        r[:, i] = mm
    return temps, r


def archive(first: date, last: date, *, frost: dict[date, float] | None = None) -> Archive:
    """Daily rain 0 and hourly 10 degC from `first` to `last`; frost[day] = that night's minimum."""
    rain: dict[date, float | None] = {}
    hourly: list[tuple[datetime, float | None]] = []
    d = first
    while d <= last:
        rain[d] = 0.0
        for h in range(24):
            local = datetime(d.year, d.month, d.day, h)
            t = (frost or {}).get(d, 10.0) if 2 <= h <= 6 else 10.0
            hourly.append((local - timedelta(hours=3), t))
        d += timedelta(days=1)
    return build_archive("test", rain, hourly)
