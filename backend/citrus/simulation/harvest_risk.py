"""Harvest risk inside the simulation (M6.2, ADR-0005).

Per season two paths of the same rules: the realized one, from the weather of the real dates the
season replays (what the harvest report will contain), and the expected one, the climatology of
the marketing years before the played one (what an investor can know when choosing a day).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

import numpy as np

from citrus.risk import calendar, rules
from citrus.risk.params import RiskParams
from citrus.risk.weather import Archive
from citrus.simulation import model
from citrus.simulation.model import PPM, DayRisk
from citrus.simulation.real import RealDataError, marketing_year_of
from citrus.simulation.scenario import CropSpecV2, ScenarioV2, SeasonSchedule, marketing_year_start_day

WET_HARVEST_DOWNGRADE = 0.1  # share of A/B moving one grade down when picked in the rain


def _downgrade(probs: tuple[float, float, float], d: float) -> tuple[float, float, float]:
    a, b, c = probs
    return a * (1 - d), b * (1 - d) + a * d, c + b * d


@dataclass(frozen=True)
class SeasonRisk:
    profile: str
    params: RiskParams
    window_start_day: int
    window_end_day: int
    real: rules.Path  # one path (Y = 1), realized weather
    expected: calendar.Expected
    real_year: int  # the real marketing year played

    def _i(self, day: int) -> int:
        if not self.window_start_day <= day <= self.window_end_day:
            raise ValueError(f"day {day} is outside the harvest window")
        return day - self.window_start_day

    def survival_ppm(self, day: int) -> int:
        return round(float(self.real.survival[0, self._i(day)]) * PPM)

    def grades(self, day: int, *, wet: bool = False) -> tuple[float, float, float]:
        a, b, c = (float(x) for x in self.real.grades[0, self._i(day)])
        return _downgrade((a, b, c), WET_HARVEST_DOWNGRADE) if wet else (a, b, c)

    def harvestable(self, day: int) -> bool:
        return bool(self.real.harvestable[0, self._i(day)])

    def expected_day(self, day: int) -> DayRisk:
        i = self._i(day)
        return round(float(self.expected.survival[i]) * PPM), tuple(float(x) for x in self.expected.grades[i])

    def expected_by_day(self) -> dict[int, DayRisk]:
        return {d: self.expected_day(d) for d in range(self.window_start_day, self.window_end_day + 1)}

    def evidence(self, day: int, *, wet: bool) -> dict[str, object]:
        i = self._i(day)
        return {
            "profile": self.profile,
            "survival": round(float(self.real.survival[0, i]), 6),
            "grades": [round(p, 6) for p in self.grades(day, wet=wet)],
            "frost_degree_hours": round(float(self.real.frost_dh[0, : i + 1].sum()), 2),
            "wet_harvest": wet,
        }


def build(
    archive: Archive,
    sc: ScenarioV2,
    crop: CropSpecV2,
    schedule: SeasonSchedule,
    real_date: Mapping[int, date],
    season_factor: float,
) -> SeasonRisk | None:
    """None for crops without a risk profile."""
    assert sc.harvest_risk is not None
    p = sc.harvest_risk.params(crop.code)
    if p is None:
        return None
    base_day = marketing_year_start_day(sc, schedule.marketing_year)
    first_day = max(0, base_day + calendar.first_offset(p, crop.harvest_window))
    days = range(first_day, schedule.window_end_day + 1)
    if any(d not in real_date for d in days):
        raise RealDataError(f"{crop.code} {schedule.marketing_year}: no real date for every risk day")
    dates = [real_date[d] for d in days]
    if not archive.complete(dates):
        raise RealDataError(
            f"{crop.code} {schedule.marketing_year}: hourly weather incomplete for {dates[0]}..{dates[-1]}; "
            "run `citrus data fetch weather-hourly` and `citrus data ingest weather-hourly`"
        )
    temps, rain = archive.arrays(dates)
    start = schedule.window_start_day - first_day
    real = rules.path(
        p,
        temps[None],
        rain[None],
        start,
        np.asarray(model.grade_probabilities(season_factor)),
        sc.harvest_risk.rain_block_mm,
    )
    # The expectation lines up the real window on its own marketing year's calendar.
    real_start = real_date[schedule.window_start_day]
    year = marketing_year_of(real_start)
    offset = (real_start - date(year, 9, 1)).days
    window = (offset, offset + schedule.window_end_day - schedule.window_start_day)
    expected = calendar.climatology(
        archive,
        p,
        window,
        calendar.reference_years(year),
        model.grade_probabilities(1.0),
        sc.harvest_risk.rain_block_mm,
    )
    return SeasonRisk(
        profile=sc.harvest_risk.crops[crop.code],
        params=p,
        window_start_day=schedule.window_start_day,
        window_end_day=schedule.window_end_day,
        real=real,
        expected=expected,
        real_year=year,
    )
