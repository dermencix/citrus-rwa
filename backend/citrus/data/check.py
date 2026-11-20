"""Cross-row quality checks and the coverage report behind `citrus data check` and `/data/sources`."""

import bisect
import itertools
import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Date, cast, delete, func, insert, select, update
from sqlalchemy.orm import Session

from citrus.data.sources import antalya, ecb, halgov, openmeteo, tcmb, usda_psd
from citrus.db.models import (
    CpiMonthly,
    DataFile,
    DataIssue,
    FxDaily,
    MarketPrice,
    SupplyAnnual,
    WeatherDaily,
    WeatherHourly,
)

# A row is an outlier if its price is more than 5x above or below the median of the same
# product/variety/kind over the previous 30 days. The window is trailing so that whether a row is
# excluded depends only on what was known by its trade day: later prices never change a past week's
# series (the as-of rule of ADR-0004).
OUTLIER_WINDOW_DAYS = 30
OUTLIER_FACTOR = Decimal(5)
OUTLIER_MIN_NEIGHBOURS = 4
CHECK_FILE = "(check)"  # raw_file marker for issues raised here, so a re-run replaces them


@dataclass(frozen=True, slots=True)
class SourceCoverage:
    source: str
    files: int
    failed_files: int
    rows: int
    first_day: date | None
    last_day: date | None
    days_with_data: int
    longest_gap_days: int
    issues: dict[str, int]  # severity -> count


@dataclass
class CheckReport:
    sources: list[SourceCoverage] = field(default_factory=list)
    outliers: int = 0
    critical: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.critical


def find_outliers(points: Sequence[tuple[date, Decimal]]) -> list[tuple[int, Decimal]]:
    """Outliers of one series given as (trade day, price) sorted by day: (index, trailing median).
    Only rows of the previous `OUTLIER_WINDOW_DAYS` days (strictly before the row's day) count."""
    days = [d for d, _ in points]
    out: list[tuple[int, Decimal]] = []
    for i, (day, price) in enumerate(points):
        lo = bisect.bisect_left(days, day - timedelta(days=OUTLIER_WINDOW_DAYS))
        hi = bisect.bisect_left(days, day)
        if hi - lo < OUTLIER_MIN_NEIGHBOURS:
            continue
        median = Decimal(statistics.median(p for _, p in points[lo:hi]))
        if price > median * OUTLIER_FACTOR or price * OUTLIER_FACTOR < median:
            out.append((i, median))
    return out


def mark_outliers(s: Session) -> int:
    """Flags hal.gov.tr rows whose price is > 5x off the trailing median of the same series."""
    s.execute(update(MarketPrice).where(MarketPrice.excluded.is_(True)).values(excluded=False))
    s.execute(delete(DataIssue).where(DataIssue.raw_file == CHECK_FILE))
    rows = s.execute(
        select(
            MarketPrice.id,
            MarketPrice.product,
            MarketPrice.variety,
            MarketPrice.kind,
            MarketPrice.trade_date,
            MarketPrice.avg_price,
        ).where(MarketPrice.source == halgov.SOURCE, MarketPrice.avg_price.is_not(None))
    ).all()
    series: dict[tuple[str, str, str], list[tuple[date, int, Decimal]]] = defaultdict(list)
    for id_, product, variety, kind, day, price in rows:
        if price is not None:  # filtered in SQL; narrows the type
            series[(product, variety, kind)].append((day, id_, price))
    flagged: list[int] = []
    issues: list[dict[str, object]] = []
    for (product, variety, kind), points in series.items():
        points.sort()
        for i, median in find_outliers([(day, price) for day, _, price in points]):
            day, id_, price = points[i]
            flagged.append(id_)
            issues.append(
                {
                    "source": halgov.SOURCE,
                    "raw_file": CHECK_FILE,
                    "rule": "outlier",
                    "severity": "warning",
                    "day": day,
                    "detail": {
                        "product": product,
                        "variety": variety,
                        "kind": kind,
                        "price": str(price),
                        "median": str(median),
                    },
                }
            )
    if flagged:
        for i in range(0, len(flagged), 5_000):
            s.execute(
                update(MarketPrice).where(MarketPrice.id.in_(flagged[i : i + 5_000])).values(excluded=True)
            )
        s.execute(insert(DataIssue), issues)
    return len(flagged)


def _longest_gap(days: list[date]) -> int:
    return max(((b - a).days - 1 for a, b in itertools.pairwise(days)), default=0)


def _issue_counts(s: Session, source: str) -> dict[str, int]:
    return {
        sev: n
        for sev, n in s.execute(
            select(DataIssue.severity, func.count())
            .where(DataIssue.source == source)
            .group_by(DataIssue.severity)
        )
    }


def _files(s: Session, source: str) -> tuple[int, int]:
    total = s.scalar(select(func.count()).select_from(DataFile).where(DataFile.source == source)) or 0
    failed = (
        s.scalar(
            select(func.count())
            .select_from(DataFile)
            .where(DataFile.source == source, DataFile.status == "failed")
        )
        or 0
    )
    return total, failed


def coverage(s: Session) -> list[SourceCoverage]:
    out: list[SourceCoverage] = []
    for source in (halgov.SOURCE, antalya.SOURCE):
        days = sorted(
            s.scalars(select(MarketPrice.trade_date).where(MarketPrice.source == source).distinct())
        )
        rows = (
            s.scalar(select(func.count()).select_from(MarketPrice).where(MarketPrice.source == source)) or 0
        )
        files, failed = _files(s, source)
        out.append(
            SourceCoverage(
                source, files, failed, rows, days[0] if days else None, days[-1] if days else None,
                len(days), _longest_gap(days), _issue_counts(s, source),
            )
        )  # fmt: skip
    for location in sorted(set(s.scalars(select(WeatherDaily.location).distinct()))):
        days = sorted(s.scalars(select(WeatherDaily.day).where(WeatherDaily.location == location)))
        files, failed = _files(s, openmeteo.SOURCE)
        out.append(
            SourceCoverage(
                f"{openmeteo.SOURCE}:{location}", files, failed, len(days), days[0], days[-1], len(days),
                _longest_gap(days), _issue_counts(s, openmeteo.SOURCE),
            )
        )  # fmt: skip
    for location in sorted(set(s.scalars(select(WeatherHourly.location).distinct()))):
        hour_days = sorted(
            s.scalars(
                select(cast(WeatherHourly.ts, Date)).where(WeatherHourly.location == location).distinct()
            )
        )
        rows = (
            s.scalar(
                select(func.count()).select_from(WeatherHourly).where(WeatherHourly.location == location)
            )
            or 0
        )
        files, failed = _files(s, openmeteo.HOURLY_SOURCE)
        out.append(
            SourceCoverage(
                f"{openmeteo.HOURLY_SOURCE}:{location}", files, failed, rows, hour_days[0], hour_days[-1],
                len(hour_days), _longest_gap(hour_days), _issue_counts(s, openmeteo.HOURLY_SOURCE),
            )
        )  # fmt: skip
    months = sorted(s.scalars(select(CpiMonthly.month)))
    files, failed = _files(s, tcmb.SOURCE)
    out.append(
        SourceCoverage(
            tcmb.SOURCE, files, failed, len(months), months[0] if months else None,
            months[-1] if months else None, len(months), 0, _issue_counts(s, tcmb.SOURCE),
        )
    )  # fmt: skip
    fx_days = sorted(s.scalars(select(FxDaily.day)))
    if fx_days:
        files, failed = _files(s, ecb.SOURCE)
        out.append(
            SourceCoverage(
                ecb.SOURCE, files, failed, len(fx_days), fx_days[0], fx_days[-1], len(fx_days),
                _longest_gap(fx_days), _issue_counts(s, ecb.SOURCE),
            )
        )  # fmt: skip
    years = sorted(set(s.scalars(select(SupplyAnnual.market_year))))
    if years:
        files, failed = _files(s, usda_psd.SOURCE)
        rows = s.scalar(select(func.count()).select_from(SupplyAnnual)) or 0
        out.append(
            SourceCoverage(
                usda_psd.SOURCE, files, failed, rows, date(years[0], 10, 1), date(years[-1], 10, 1),
                len(years), 0, _issue_counts(s, usda_psd.SOURCE),
            )
        )  # fmt: skip
    return out


def run_check(s: Session) -> CheckReport:
    report = CheckReport()
    report.outliers = mark_outliers(s)
    report.sources = coverage(s)
    by_source = {c.source: c for c in report.sources}

    for c in report.sources:
        if c.failed_files:
            report.critical.append(f"{c.source}: {c.failed_files} file(s) could not be parsed")

    hal = by_source[halgov.SOURCE]
    cpi = by_source[tcmb.SOURCE]
    if hal.rows == 0:
        report.warnings.append(
            "hal.gov.tr: no prices ingested yet (citrus data fetch halgov; citrus data ingest)"
        )
    if cpi.rows == 0:
        report.critical.append("CPI: no index ingested (citrus data fetch cpi; citrus data ingest)")
    elif hal.first_day is not None and cpi.first_day is not None and hal.first_day < cpi.first_day:
        report.critical.append(f"CPI starts {cpi.first_day}, after the first price day {hal.first_day}")
    elif hal.last_day is not None and cpi.last_day is not None:
        lag = (hal.last_day.year - cpi.last_day.year) * 12 + hal.last_day.month - cpi.last_day.month
        if lag > 2:
            report.critical.append(f"CPI ends {cpi.last_day:%Y-%m}, {lag} months before the last price day")
        elif lag > 0:
            report.warnings.append(
                f"CPI ends {cpi.last_day:%Y-%m}; prices after it use that month's index (not yet published)"
            )
    if hal.longest_gap_days > 14:
        report.warnings.append(f"hal.gov.tr: longest gap without data is {hal.longest_gap_days} days")
    if not any(c.source.startswith(openmeteo.SOURCE) for c in report.sources):
        report.warnings.append("weather: no location ingested (citrus data fetch weather --location kumluca)")
    return report
