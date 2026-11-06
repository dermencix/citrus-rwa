"""Naive forecasts of the weekly real price, to show the dataset is usable and to give v0.3's models
something to beat. Only in-season weeks are scored."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from citrus.data.series import WeekPoint

SPLITS = {"train": (None, 2023), "validation": (2024, 2024), "test": (2025, 2025)}


@dataclass(frozen=True, slots=True)
class Score:
    crop: str
    model: str
    split: str
    n: int
    mae: float | None  # base-month TL/kg
    mape: float | None  # %


def _split_of(week: date) -> str | None:
    for name, (lo, hi) in SPLITS.items():
        if (lo is None or week.year >= lo) and week.year <= hi:
            return name
    return None


def last_week(points: Sequence[WeekPoint]) -> dict[date, Decimal]:
    """Forecast for week t = real price of week t-1, if that week was in season."""
    by_week = {p.week: p for p in points if p.in_season}
    return {w: by_week[w - timedelta(days=7)].real for w in by_week if w - timedelta(days=7) in by_week}


def same_week_last_year(points: Sequence[WeekPoint]) -> dict[date, Decimal]:
    """Forecast for week t = the in-season week 52 weeks earlier (±1 week, nearest first)."""
    by_week = {p.week: p for p in points if p.in_season}
    out: dict[date, Decimal] = {}
    for w in by_week:
        for shift in (52, 51, 53):
            prev = w - timedelta(weeks=shift)
            if prev in by_week:
                out[w] = by_week[prev].real
                break
    return out


MODELS = {"last_week": last_week, "same_week_last_year": same_week_last_year}


def score(crop: str, points: Sequence[WeekPoint]) -> list[Score]:
    actual = {p.week: p.real for p in points if p.in_season}
    scores: list[Score] = []
    for model, forecast in MODELS.items():
        predicted = forecast(points)
        for split in SPLITS:
            errs = [
                (abs(float(actual[w] - f)), abs(float((actual[w] - f) / actual[w])))
                for w, f in predicted.items()
                if _split_of(w) == split and actual[w] > 0
            ]
            n = len(errs)
            scores.append(
                Score(
                    crop=crop,
                    model=model,
                    split=split,
                    n=n,
                    mae=sum(e for e, _ in errs) / n if n else None,
                    mape=100 * sum(p for _, p in errs) / n if n else None,
                )
            )
    return scores
