"""A rough reality check (ADR-0005): do bad weather years line up with bad national crops?

National production (USDA PSD, Turkey) is detrended (log production minus a linear trend), then its
rank correlation with two weather signals is reported per commodity:
- the season weather factor of the producing regions (ADR-0003 rule, frost included), and
- the harvest-risk rules' season value at Kumluca (quality-weighted share kept, uniform harvest).

This is not a validation: one orchard's weather against a country's crop, ~35 years, and production
also moves with plantings, prices and alternate bearing. Coefficients are not tuned to it.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
from scipy.stats import spearmanr


def detrended(series: Mapping[int, float]) -> dict[int, float]:
    """log(value) minus its least-squares linear trend over the years present."""
    years = sorted(y for y, v in series.items() if v > 0)
    if len(years) < 3:
        return {}
    x = np.array(years, dtype=float)
    y = np.log(np.array([series[t] for t in years]))
    slope, intercept = np.polyfit(x, y, 1)
    return {t: float(v - (slope * t + intercept)) for t, v in zip(years, y, strict=True)}


@dataclass(frozen=True)
class YearRow:
    year: int
    production_kt: float
    anomaly: float  # detrended log production
    factor: float | None
    rule_value: float | None


@dataclass(frozen=True)
class Comparison:
    commodity: str
    profile: str
    rows: list[YearRow]
    rho_factor: float | None
    p_factor: float | None
    n_factor: int
    rho_rule: float | None
    p_rule: float | None
    n_rule: int


def _rho(pairs: list[tuple[float, float]]) -> tuple[float | None, float | None]:
    if len(pairs) < 5:
        return None, None
    a, b = zip(*pairs, strict=True)
    res = spearmanr(a, b)
    rho, p = float(res.statistic), float(res.pvalue)  # type: ignore[attr-defined]
    return (None, None) if math.isnan(rho) else (rho, p)


def compare(
    commodity: str,
    profile: str,
    production: Mapping[int, float],
    factor: Mapping[int, float],
    rule_value: Mapping[int, float],
    first_year: int,
) -> Comparison:
    anomaly = detrended({y: v for y, v in production.items() if y >= first_year})
    rows = [
        YearRow(y, production[y], a, factor.get(y), rule_value.get(y)) for y, a in sorted(anomaly.items())
    ]
    f_pairs = [(r.factor, r.anomaly) for r in rows if r.factor is not None]
    r_pairs = [(r.rule_value, r.anomaly) for r in rows if r.rule_value is not None]
    rho_f, p_f = _rho(f_pairs)
    rho_r, p_r = _rho(r_pairs)
    return Comparison(commodity, profile, rows, rho_f, p_f, len(f_pairs), rho_r, p_r, len(r_pairs))


def report_lines(results: list[Comparison]) -> list[str]:
    def fmt(v: float | None) -> str:
        return "—" if v is None else f"{v:+.2f}"

    def pval(v: float | None) -> str:
        return "—" if v is None else f"{v:.3f}"

    lines = [
        "# Hasat riski: ulusal rekolteyle kaba kontrol (citrus risk check)",
        "",
        "Spearman rho: hava sinyali ile trendden arındırılmış log üretim arasında. Pozitif = kötü hava yılı,",
        "kötü rekolte yılı. Doğrulama değildir (tek bahçe havası ile ulusal üretim).",
        "",
        "| Ürün | Profil | rho (sezon faktörü) | p | n | rho (risk kuralları) | p | n |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in results:
        lines.append(
            f"| {c.commodity} | {c.profile} | {fmt(c.rho_factor)} | {pval(c.p_factor)} | {c.n_factor} "
            f"| {fmt(c.rho_rule)} | {pval(c.p_rule)} | {c.n_rule} |"
        )
    for c in results:
        worst = sorted((r for r in c.rows if r.rule_value is not None), key=lambda r: r.rule_value or 0)[:5]
        lines += [
            "",
            f"## {c.commodity}: risk kurallarına göre en kötü beş yıl",
            "",
            "| Yıl | Üretim (bin t) | Trend sapması | Sezon faktörü | Kural değeri |",
            "|---|---|---|---|---|",
        ]
        for r in worst:
            factor = "—" if r.factor is None else f"{r.factor:.2f}"
            lines.append(
                f"| {r.year}/{(r.year + 1) % 100:02d} | {r.production_kt:,.0f} | {r.anomaly:+.2f} "
                f"| {factor} | {r.rule_value:.3f} |"
            )
    return lines
