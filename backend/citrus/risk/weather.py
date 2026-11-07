"""Weather arrays for the rules: per local day, 24 hourly temperatures and the day's rain."""

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import numpy as np

# Hours are stored in UTC; a fixed UTC+3 (Turkey's offset since 2016, one hour off in older winters)
# assigns them to local days. Frost nights peak at 2-7 local, far from midnight, so the hour of
# daylight saving time never moves a frost into another day.
LOCAL_OFFSET = timedelta(hours=3)
HOURS = 24


@dataclass(frozen=True)
class Archive:
    location: str
    index: Mapping[date, int]  # local day -> row
    temps: np.ndarray  # (D, 24), NaN where an hour is missing
    rain: np.ndarray  # (D,), NaN where the day is missing
    content_hash: str

    def arrays(self, days: Sequence[date]) -> tuple[np.ndarray, np.ndarray]:
        """(temps (n, 24), rain (n,)) for `days`; days not in the archive are all NaN."""
        rows = np.array([self.index.get(d, -1) for d in days], dtype=np.int64)
        temps = np.full((len(days), HOURS), np.nan)
        rain = np.full(len(days), np.nan)
        ok = rows >= 0
        temps[ok] = self.temps[rows[ok]]
        rain[ok] = self.rain[rows[ok]]
        return temps, rain

    def complete(self, days: Sequence[date]) -> bool:
        """Every day has its rain and at least 20 of its 24 hours."""
        temps, rain = self.arrays(days)
        return bool(np.all(~np.isnan(rain)) and np.all(np.sum(~np.isnan(temps), axis=1) >= 20))


def build_archive(
    location: str,
    daily_rain: Mapping[date, float | None],
    hourly: Iterable[tuple[datetime, float | None]],
) -> Archive:
    by_day: dict[date, list[float]] = defaultdict(lambda: [np.nan] * HOURS)
    digest = hashlib.sha256()
    for ts, t in sorted(hourly):
        local = ts + LOCAL_OFFSET
        by_day[local.date()][local.hour] = np.nan if t is None else float(t)
        digest.update(f"{ts.isoformat()}={t};".encode())
    days = sorted(set(by_day) | set(daily_rain))
    for d in days:
        r = daily_rain.get(d)
        digest.update(f"{d.isoformat()}:{r};".encode())
    temps = np.array([by_day[d] if d in by_day else [np.nan] * HOURS for d in days], dtype=float)
    rain = np.array([np.nan if daily_rain.get(d) is None else float(daily_rain[d]) for d in days])  # type: ignore[arg-type]
    return Archive(
        location=location,
        index={d: i for i, d in enumerate(days)},
        temps=temps.reshape(len(days), HOURS),
        rain=rain,
        content_hash="0x" + digest.hexdigest(),
    )
