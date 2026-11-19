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
    # Operational measures (simulation/operations.py); only when every run file carries them.
    ("lost_share", "Kayıp payı"),
    ("consumed_share", "Tüketim payı"),
    ("hal_quota_unsold_kg", "Hal kotası yüzünden çürüyen (kg)"),
    ("hal_wait_mean", "Hal'de ortalama bekleme (gün)"),
)
SHARES = frozenset({"grade_a_share", "lost_share", "consumed_share"})
DECIMALS = frozenset({"hal_wait_mean"})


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
        **_operations(outcome.get("operations")),
    }


def _operations(ops: Mapping[str, Any] | None) -> dict[str, float]:
    if not ops:
        return {}
    wait = ops["hal"]["wait_days"]["mean"]
    return {
        "lost_share": ops["losses"]["lost_share"] or 0.0,
        "consumed_share": ops["consumed"]["share"] or 0.0,
        "hal_quota_unsold_kg": ops["hal"]["unsold_grams"]["quota"] / 1000,
        "hal_wait_mean": float(wait) if wait is not None else 0.0,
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
    if key in SHARES:
        return f"{v:+.1%}"
    return f"{v:+,.1f}" if key in DECIMALS else f"{v:+,.0f}"


def _abs(key: str, v: float) -> str:
    if key in SHARES:
        return f"{v:.1%}"
    return f"{v:,.1f}" if key in DECIMALS else f"{v:,.0f}"


def shown(ps: Sequence[Pair]) -> list[tuple[str, str]]:
    """The metrics every run of the comparison has (older run files lack the operational ones)."""
    return [(k, lbl) for k, lbl in METRICS if all(k in p.base and k in p.other for p in ps)]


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
    cols = shown(ps)
    for key, label in cols:
        d = [p.diff(key) for p in ps]
        stats = " | ".join(_fmt(key, v) for v in (sum(d) / len(d), min(d), max(d)))
        cells = " | ".join(_fmt(key, x) for x in d)
        lines.append(f"| {label} | {stats} | {cells} |")
    lines += [
        "",
        "## Mutlak değerler",
        "",
        "| Seed | Politika | " + " | ".join(lbl for _, lbl in cols) + " |",
    ]
    lines += ["|---:|---|" + "---:|" * len(cols)]
    for p in ps:
        for name, m in (("naive", p.base), ("optimizer", p.other)):
            vals = " | ".join(_abs(k, m[k]) for k, _ in cols)
            lines.append(f"| {p.seed} | {name} | {vals} |")
    return lines
