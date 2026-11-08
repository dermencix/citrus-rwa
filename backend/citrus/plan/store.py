"""The only module of `citrus.plan` that reads the database: weekly real prices and the weather archive."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from citrus.data.series import WeekPoint
from citrus.risk.store import load_archive
from citrus.risk.weather import Archive
from citrus.simulation import real
from citrus.simulation.scenario import CropSpecV2, ScenarioV2


@dataclass(frozen=True)
class PlanInputs:
    archive: Archive
    points: dict[int, list[WeekPoint]]  # crop id -> weekly real prices


def load_inputs(s: Session, sc: ScenarioV2, crops: list[CropSpecV2]) -> PlanInputs:
    return PlanInputs(
        archive=load_archive(s, sc.weather.location),
        points={c.id: real.crop_points(s, sc, c) for c in crops},
    )
