"""Closed-loop policy comparison (M6.3): paired runs of one scenario, same seed, naive vs optimizer.

Input: the outcome files `citrus simulate` writes to data/plan/runs/. Each seed's two runs share
yield, grade and behaviour draws, so their difference comes from the policy (ADR-0006). This shows
that the rule works inside the simulation, not in the real world.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

WEI = 10**18

METRICS: tuple[tuple[str, str], ...] = (
    ("investors_sim", "Yatırımcıların SIM değişimi"),
    ("investor_hal_sim", "Yatırımcıların Hal geliri (SIM)"),
    ("hal_paid_sim", "Hal'in toplam ödemesi (SIM)"),
    ("harvested_kg", "Hasat (kg)"),
    ("grade_a_share", "A kalite payı"),
    ("wasted_kg", "İmha (kg)"),
    ("postponements", "Yağıştan erteleme (ağaç)"),
)


def metrics(outcome: Mapping[str, Any]) -> dict[str, float]:
    harvested = outcome["harvested_grams"]
    grade_a = sum(c["a"] for c in outcome["by_crop"].values())
    return {
        "investors_sim": int(outcome["investors_total_wei"]) / WEI,
        "investor_hal_sim": int(outcome["investor_hal_revenue_wei"]) / WEI,
        "hal_paid_sim": int(outcome["hal_paid_wei"]) / WEI,
        "harvested_kg": harvested / 1000,
        "grade_a_share": grade_a / harvested if harvested else 0.0,
        "wasted_kg": outcome["wasted_grams"] / 1000,
        "postponements": float(outcome["postponements"]),
    }


@dataclass(frozen=True)
class Pair:
    seed: int
    base: dict[str, float]
    other: dict[str, float]

    def diff(self, key: str) -> float:
        return self.other[key] - self.base[key]


def pairs(outcomes: Sequence[Mapping[str, Any]], base: str = "naive", other: str = "optimizer") -> list[Pair]:
    by: dict[tuple[int, str], Mapping[str, Any]] = {
        (o["seed"], o["policy"]["kind"]): o
        for o in outcomes
        if o.get("sale_order", "key") == "key"  # the M6.3 pairs differ only in the policy
    }
    seeds = sorted({seed for seed, kind in by if kind == base} & {seed for seed, kind in by if kind == other})
    return [Pair(seed, metrics(by[(seed, base)]), metrics(by[(seed, other)])) for seed in seeds]


def _fmt(key: str, v: float) -> str:
    return f"{v:+.1%}" if key == "grade_a_share" else f"{v:+,.0f}"


def report_lines(scenario: str, ps: Sequence[Pair]) -> list[str]:
    lines = [
        f"# M6.3 kapalı döngü: {scenario}, naive ve optimizer",
        "",
        "Her seed iki kez koştu: bütün yatırımcılar `naive`, sonra bütün yatırımcılar `optimizer`. Verim, "
        "kalite ve davranış çekilişleri ortak; fark politikadan geliyor. Bu, kuralın **simülasyon içinde** "
        "işe yaradığını gösterir, gerçek dünyada değil.",
        f"Seed sayısı: {len(ps)}.",
        "",
    ]
    if not ps:
        return [*lines, "Eşleşen koşu yok: `scripts/compare-policies.ps1` ile önce koşuları üret."]
    lines += [
        "| Ölçü | Ortalama fark | En kötü | En iyi | " + " | ".join(f"seed {p.seed}" for p in ps) + " |"
    ]
    lines += ["|---|---:|---:|---:|" + "---:|" * len(ps)]
    for key, label in METRICS:
        d = [p.diff(key) for p in ps]
        stats = " | ".join(_fmt(key, v) for v in (sum(d) / len(d), min(d), max(d)))
        cells = " | ".join(_fmt(key, x) for x in d)
        lines.append(f"| {label} | {stats} | {cells} |")
    lines += [
        "",
        "## Mutlak değerler",
        "",
        "| Seed | Politika | " + " | ".join(lbl for _, lbl in METRICS) + " |",
    ]
    lines += ["|---:|---|" + "---:|" * len(METRICS)]
    for p in ps:
        for name, m in (("naive", p.base), ("optimizer", p.other)):
            vals = " | ".join(f"{m[k]:.1%}" if k == "grade_a_share" else f"{m[k]:,.0f}" for k, _ in METRICS)
            lines.append(f"| {p.seed} | {name} | {vals} |")
    return lines
