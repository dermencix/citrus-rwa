"""Backtest of harvest policies on real years (ADR-0006).

For each crop and test year Y the decision is made as of the season's opening date with the
scenarios of `scenarios.build` (only earlier years), then scored on what Y really brought: its own
weather through the M6.2 rules and its own weekly prices. One unit (1 kg of expected harvest), no
capacity limits: this measures the decision rule, not the competition for days in the simulation.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from citrus.data.series import WeekPoint
from citrus.plan import cvar, scenarios
from citrus.risk.params import RiskParams
from citrus.risk.weather import Archive

SNAPSHOT_LEAD_DAYS = 7  # same as simulation.runner: the season opens a week before its plan deadline
MIN_PRICE_YEARS = 2
BACKTEST_LAMBDAS = (0.5, 1.0, 2.0)
BAND = (0.1, 0.9)


@dataclass(frozen=True)
class CropCase:
    code: str
    params: RiskParams
    window: tuple[int, int]
    plan_deadline_offset: int
    seasonal_amplitude: float  # the model curve the `naive` policy follows (simulation.model)
    points: Sequence[WeekPoint]


def decision_for(case: CropCase, year: int) -> scenarios.Decision:
    open_offset = max(1, case.window[0] - case.plan_deadline_offset - SNAPSHOT_LEAD_DAYS)
    return scenarios.Decision(
        year=year, window=case.window, as_of=date(year, 9, 1) + timedelta(days=open_offset)
    )


def unit(m: int, i: int) -> np.ndarray:
    x = np.zeros(m)
    x[i] = 1.0
    return x


@dataclass(frozen=True)
class Context:
    sset: scenarios.ScenarioSet
    case: CropCase
    real: np.ndarray  # (m,) realized revenue per day (oracle only)
    expected_value: np.ndarray  # (m,) mean over weather years of survival * grade value, no price


def naive_day(expected_value: np.ndarray, amplitude: float) -> int:
    """Today's simulation rule: the model's cosine price curve times the expected harvest value
    (M6.2 climatology), no real prices (`model.best_harvest_day`). Ties go to the earliest day."""
    m = expected_value.shape[0]
    xs = np.linspace(0.0, 1.0, m) if m > 1 else np.zeros(1)
    curve = 1.0 + amplitude * np.cos(2 * math.pi * xs)
    return int(np.argmax(curve * expected_value))


Policy = Callable[[Context], np.ndarray]


def policies() -> dict[str, Policy]:
    out: dict[str, Policy] = {
        "en erken": lambda c: unit(c.sset.r.shape[1], 0),
        "pencere ortası": lambda c: unit(c.sset.r.shape[1], c.sset.r.shape[1] // 2),
        "naive (bugünkü)": lambda c: unit(
            c.sset.r.shape[1], naive_day(c.expected_value, c.case.seasonal_amplitude)
        ),
        "beklenen gelir (λ=0)": lambda c: cvar.solve(c.sset.r, c.sset.w, lam=0.0).x,
    }
    for lam in BACKTEST_LAMBDAS:
        out[f"CVaR λ={lam:g}"] = lambda c, lam=lam: cvar.solve(c.sset.r, c.sset.w, lam=lam, alpha=0.9).x
    out["her şeyi bilen"] = lambda c: unit(c.real.shape[0], int(np.argmax(c.real)))
    return out


@dataclass(frozen=True)
class YearResult:
    crop: str
    year: int
    scenarios: int
    price_years: tuple[int, ...]
    revenue: dict[str, float]  # policy -> realized SIM per expected kg
    band_coverage: float  # share of window days whose real price is inside the scenarios' 10-90% band
    split_days: int  # days with a share >= 5% in the lambda=1 split


def run_case(
    case: CropCase,
    archive: Archive,
    year: int,
    *,
    base_grades: Sequence[float],
    rain_block_mm: float,
    grade_factors_bps: dict[int, int],
) -> YearResult | None:
    decision = decision_for(case, year)
    try:
        sset = scenarios.build(
            archive,
            case.points,
            case.params,
            decision,
            base_grades=base_grades,
            rain_block_mm=rain_block_mm,
            grade_factors_bps=grade_factors_bps,
        )
        weather = scenarios.realized_weather(archive, case.params, decision, base_grades, rain_block_mm)
        price = scenarios.realized_prices(case.points, decision)
    except scenarios.ScenarioDataError:
        return None
    if len(sset.price_years) < MIN_PRICE_YEARS:
        return None
    paths = scenarios.price_paths(case.points, decision)
    real_paths = scenarios.PricePaths(years=(year,), b_price=price[None, :], ratios=(1.0,))
    real = scenarios.revenue(weather, real_paths, scenarios.grade_price_factors(grade_factors_bps))[0]
    lo, hi = np.quantile(paths.b_price, BAND, axis=0)
    gf = scenarios.grade_price_factors(grade_factors_bps)
    climate = scenarios.weather_paths(archive, case.params, decision, base_grades, rain_block_mm)
    expected_value = (climate.survival * (climate.grades @ gf)).mean(axis=0)
    ctx = Context(sset=sset, case=case, real=real, expected_value=expected_value)
    revenue = {name: float(real @ policy(ctx)) for name, policy in policies().items()}
    split = cvar.solve(sset.r, sset.w, lam=1.0, alpha=0.9).x
    return YearResult(
        crop=case.code,
        year=year,
        scenarios=sset.r.shape[0],
        price_years=sset.price_years,
        revenue=revenue,
        band_coverage=float(np.mean((price >= lo) & (price <= hi))),
        split_days=int(np.sum(split >= 0.05)),
    )


@dataclass(frozen=True)
class PolicySummary:
    name: str
    mean_regret: float  # mean over crop-years of 1 - revenue / oracle
    worst_regret: float
    mean_revenue_ratio: float  # mean of revenue / revenue of `naive (bugünkü)`
    wins_vs_naive: int  # crop-years with revenue above naive


def summarize(results: Sequence[YearResult]) -> list[PolicySummary]:
    if not results:
        return []
    names = list(results[0].revenue)
    out = []
    for name in names:
        regret = [1 - r.revenue[name] / r.revenue["her şeyi bilen"] for r in results]
        ratio = [r.revenue[name] / r.revenue["naive (bugünkü)"] for r in results]
        wins = sum(r.revenue[name] > r.revenue["naive (bugünkü)"] + 1e-9 for r in results)
        out.append(
            PolicySummary(
                name=name,
                mean_regret=float(np.mean(regret)),
                worst_regret=float(np.max(regret)),
                mean_revenue_ratio=float(np.mean(ratio)),
                wins_vs_naive=wins,
            )
        )
    return out


def report_lines(results: Sequence[YearResult], alpha: float = 0.9) -> list[str]:
    lines = [
        "# M6.3 geri test: hasat politikaları",
        "",
        f"Karar sezon açılışında as-of verilir; puan o yılın gerçek havası (M6.2 kuralları) ve gerçek "
        f"haftalık fiyatıyla hesaplanır. Birim: beklenen 1 kg hasat başına SIM. CVaR alpha = {alpha:g}.",
        f"Kesim-yıl sayısı: {len(results)}. Örneklem küçük; farklar istatistiksel olarak sınanmadı.",
        "",
        "## Özet",
        "",
        "| Politika | Ort. pişmanlık | En kötü pişmanlık | Gelir / naive | naive'den iyi |",
        "|---|---:|---:|---:|---:|",
    ]
    for s in summarize(results):
        lines.append(
            f"| {s.name} | {s.mean_regret:.1%} | {s.worst_regret:.1%} | {s.mean_revenue_ratio:.3f} | "
            f"{s.wins_vs_naive}/{len(results)} |"
        )
    lines += ["", "## Ürün ve yıl", ""]
    if results:
        names = list(results[0].revenue)
        lines.append("| Ürün | Yıl | Senaryo | Fiyat yılları | Bant kapsaması | " + " | ".join(names) + " |")
        lines.append("|---|---:|---:|---|---:|" + "---:|" * len(names))
        for r in results:
            years = f"{r.price_years[0]}–{r.price_years[-1]}"
            vals = " | ".join(f"{r.revenue[n]:.2f}" for n in names)
            lines.append(
                f"| {r.crop} | {r.year} | {r.scenarios} | {years} | {r.band_coverage:.0%} | {vals} |"
            )
        cover = float(np.mean([r.band_coverage for r in results]))
        lines += [
            "",
            f"Fiyat senaryolarının %10–90 bandı, gerçekleşen pencere günlerinin ortalama {cover:.0%}'ini "
            "kapsıyor (hedef %80; M6.1 conformal %80 aralığı testte %80–84 kapsamıştı).",
        ]
    return lines
