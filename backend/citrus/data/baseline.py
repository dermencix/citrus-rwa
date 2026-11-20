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


@dataclass(frozen=True, slots=True)
class CommonScore:
    """Both naive models on the weeks where each has a forecast, so their errors compare like for
    like (short seasons give "same week last year" fewer weeks than "last week")."""

    crop: str
    split: str
    weeks: int  # scorable in-season weeks of the split
    coverage: dict[str, float]  # model -> % of those weeks it forecasts
    n_common: int
    mae: dict[str, float | None]  # model -> MAE on the common weeks, base-month TL/kg
    mape: dict[str, float | None]  # model -> MAPE on the common weeks, %


def score_common(crop: str, points: Sequence[WeekPoint]) -> list[CommonScore]:
    actual = {p.week: p.real for p in points if p.in_season and p.real > 0}
    predicted = {model: forecast(points) for model, forecast in MODELS.items()}
    out: list[CommonScore] = []
    for split in SPLITS:
        weeks = {w for w in actual if _split_of(w) == split}
        common = set(weeks)
        for p in predicted.values():
            common &= p.keys()
        mae: dict[str, float | None] = {}
        mape: dict[str, float | None] = {}
        for model, p in predicted.items():
            errs = [abs(float(actual[w] - p[w])) for w in sorted(common)]
            mae[model] = sum(errs) / len(errs) if errs else None
            mape[model] = (
                100 * sum(e / float(actual[w]) for e, w in zip(errs, sorted(common), strict=True)) / len(errs)
                if errs
                else None
            )
        out.append(
            CommonScore(
                crop=crop,
                split=split,
                weeks=len(weeks),
                coverage={
                    m: 100 * len(weeks & p.keys()) / len(weeks) if weeks else 0.0
                    for m, p in predicted.items()
                },
                n_common=len(common),
                mae=mae,
                mape=mape,
            )
        )
    return out
