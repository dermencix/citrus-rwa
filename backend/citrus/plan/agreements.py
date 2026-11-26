"""Producer agreement comparison (M11.5, ADR-0013): who carries the risk under each agreement.

Input: the outcome files `citrus simulate` writes to data/plan/runs/, three scenarios per seed that
differ only in the agreement: `<base>` (harvest share), `<base>-fixed` and `<base>-hybrid`. Yields,
grades, prices and behaviour draws are shared per seed, so the differences come from the agreement.
The results hold inside the simulation, not in the real world.

Per season the outcome carries what the agreement split was worth at the Hal reference of each
harvest day (`season_results`): the beneficiary's net is its share's value minus the fees it paid,
the producer's its share's value (own trees and forfeited shares included) plus the fees. Values are
per tree, so seasons of different crops sit in one distribution; its worst 10% is the tail measure.
Pure: nothing here reads files or the database.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

WEI = 10**18
TAIL = 0.10  # the worst share of season results the tail measure averages

KINDS: tuple[tuple[str, str, str], ...] = (
    # (agreement kind, scenario suffix, label)
    ("harvest_share", "", "Hasat paylaşımı"),
    ("fixed_fee", "-fixed", "Sabit ücret"),
    ("hybrid", "-hybrid", "Hibrit"),
)


def scenario_names(base: str) -> dict[str, str]:
    """Agreement kind -> scenario name of its run files."""
    return {kind: base + suffix for kind, suffix, _ in KINDS}


def tail_mean(values: Sequence[float], share: float = TAIL) -> float | None:
    """Mean of the worst `share` of the values (at least one), or None without values."""
    if not values:
        return None
    k = max(1, math.ceil(len(values) * share))
    return sum(sorted(values)[:k]) / k


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _std(values: Sequence[float]) -> float | None:
    if len(values) < 2:
        return None
    m = sum(values) / len(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


@dataclass
class Result:
    """One agreement's runs over the paired seeds (amounts in SIM, produce in kg)."""

    kind: str
    label: str
    seeds: list[int] = field(default_factory=list)
    investors_sim: list[float] = field(default_factory=list)  # per seed
    producer_sim: list[float] = field(default_factory=list)
    fees_sim: list[float] = field(default_factory=list)
    forfeited_trees: list[float] = field(default_factory=list)
    forfeited_kg: list[float] = field(default_factory=list)
    investor_hal_kg: list[float] = field(default_factory=list)
    beneficiary_per_tree: list[float] = field(default_factory=list)  # per seed x season
    producer_per_tree: list[float] = field(default_factory=list)
    tree_value: dict[str, list[float]] = field(default_factory=dict)  # crop -> per seed, SIM
    list_price: dict[str, float] = field(default_factory=dict)
    equivalent_fee: dict[str, list[float]] = field(default_factory=dict)
    scenario_fee: float = 0.0
    share_bps: int = 0


def _add(r: Result, outcome: Mapping[str, Any]) -> None:
    r.seeds.append(int(outcome["seed"]))
    investors = outcome["investor_sim_change_wei"]
    r.investors_sim.append(int(outcome["investors_total_wei"]) / WEI)
    r.producer_sim.append(int(outcome["producer_sim_change_wei"]) / WEI)
    r.fees_sim.append(int(outcome.get("fees_paid_total_wei", "0")) / WEI)
    r.forfeited_trees.append(float(outcome.get("forfeited_trees", 0)))
    r.forfeited_kg.append(outcome.get("forfeited_grams", 0) / 1000)
    hal = outcome["hal_sales_by_account"]
    r.investor_hal_kg.append(sum(v["grams"] for k, v in hal.items() if k in investors) / 1000)
    for s in outcome["season_results"]:
        fees = int(s["fees_wei"])
        if s["investor_trees"]:
            r.beneficiary_per_tree.append(
                (int(s["beneficiary_value_wei"]) - fees) / s["investor_trees"] / WEI
            )
        if s["trees"]:
            r.producer_per_tree.append((int(s["producer_value_wei"]) + fees) / s["trees"] / WEI)
    for crop, v in outcome.get("tree_value", {}).items():
        if v.get("mean_value_wei") is not None:
            r.tree_value.setdefault(crop, []).append(int(v["mean_value_wei"]) / WEI)
        r.list_price[crop] = int(v["list_price_wei"]) / WEI
    for crop, v in outcome.get("equivalent_fee", {}).items():
        r.equivalent_fee.setdefault(crop, []).append(float(v["fee_sim"]))
    agreement = outcome.get("agreement") or {}
    r.scenario_fee = float(agreement.get("fixed_fee_sim") or 0)
    r.share_bps = int(agreement.get("beneficiary_share_bps", 0))


def compare(
    outcomes: Iterable[Mapping[str, Any]], base: str, seeds: Sequence[int] | None = None
) -> tuple[list[Result], list[str]]:
    """The three agreements over the seeds every one of them ran (naive policy, key sale order),
    and what is missing for the other seeds ("<scenario> seed <n>")."""
    names = scenario_names(base)
    by: dict[tuple[str, int], Mapping[str, Any]] = {}
    for o in outcomes:
        if o.get("policy", {}).get("kind") != "naive" or o.get("sale_order", "key") != "key":
            continue
        if "season_results" not in o:  # written before M11.5
            continue
        by[(o["scenario"], int(o["seed"]))] = o
    wanted = sorted(seeds) if seeds else sorted({seed for _, seed in by})
    missing = [f"{names[k]} seed {s}" for s in wanted for k, _, _ in KINDS if (names[k], s) not in by]
    paired = [s for s in wanted if all((names[k], s) in by for k, _, _ in KINDS)]
    results = []
    for kind, _, label in KINDS:
        r = Result(kind, label)
        for s in paired:
            _add(r, by[(names[kind], s)])
        results.append(r)
    return results, missing


def _sim(v: float | None, sign: bool = False) -> str:
    if v is None:
        return "–"
    return (f"{v:+,.0f}" if sign else f"{v:,.0f}").replace(",", ".")


def _kg(v: float | None) -> str:
    return "–" if v is None else f"{v:,.0f}".replace(",", ".")


def report_lines(base: str, results: Sequence[Result], missing: Sequence[str]) -> list[str]:
    seeds = results[0].seeds if results else []
    lines = [
        f"# M11.5 sözleşme karşılaştırması: {base}",
        "",
        "Her seed üç kez koştu; yalnız üretici sözleşmesi farklı (hasat paylaşımı %70, sabit ücret, hibrit). "
        "Verim, kalite, fiyat ve davranış çekilişleri ortak; fark sözleşmeden geliyor. Sonuçlar "
        "**simülasyon içinde** geçerlidir. Ücretler senaryo değeridir; denk ücret aşağıda. "
        "Bu senaryoda borsa yok: ürün Hal'e gider.",
        f"Eşli seed: {', '.join(map(str, seeds)) or 'yok'}.",
        "",
    ]
    if missing:
        lines += ["Eksik koşular: " + ", ".join(missing) + ".", ""]
    if not seeds:
        return [*lines, "Eşleşen koşu yok: `scripts/compare-agreements.ps1` ile önce koşuları üret."]

    lines += [
        "## Kim ne aldı (seed ortalaması, SIM)",
        "",
        "| Ölçü | " + " | ".join(r.label for r in results) + " |",
        "|---|" + "---:|" * len(results),
    ]
    rows: list[tuple[str, Any]] = [
        ("Yatırımcıların SIM değişimi", lambda r: _sim(_mean(r.investors_sim), sign=True)),
        ("Yatırımcılar, en kötü seed", lambda r: _sim(min(r.investors_sim), sign=True)),
        ("Üreticinin SIM değişimi", lambda r: _sim(_mean(r.producer_sim), sign=True)),
        ("Ödenen hizmet bedeli", lambda r: _sim(_mean(r.fees_sim))),
        ("El konan ağaç-sezon", lambda r: f"{_mean(r.forfeited_trees) or 0:.1f}".replace(".", ",")),
        ("El konan ürün (kg)", lambda r: _kg(_mean(r.forfeited_kg))),
        ("Yatırımcıların Hal'e sattığı (kg)", lambda r: _kg(_mean(r.investor_hal_kg))),
    ]
    for label, cell in rows:
        lines.append(f"| {label} | " + " | ".join(cell(r) for r in results) + " |")

    lines += [
        "",
        "## Risk: sezon başına, ağaç başına net değer (SIM, bütün seed × sezon satırları)",
        "",
        "Hak sahibi: payının hasat günündeki Hal referansıyla değeri − ödediği ücret, "
        "yatırımcı ağacı başına. Üretici: payının değeri (kendi ağaçları ve el konan paylar dahil) "
        "+ aldığı ücret, sezondaki ağaç başına. "
        f"Kötü %{TAIL * 100:.0f}: en düşük satırların ortalaması.",
        "",
        "| Taraf | Ölçü | " + " | ".join(r.label for r in results) + " |",
        "|---|---|" + "---:|" * len(results),
    ]
    for side, attr in (("Hak sahibi", "beneficiary_per_tree"), ("Üretici", "producer_per_tree")):
        for name, fn in (
            ("Ortalama", _mean),
            ("Standart sapma", _std),
            (f"Kötü %{TAIL * 100:.0f}", tail_mean),
        ):
            cells = " | ".join(_sim(fn(getattr(r, attr))) for r in results)
            lines.append(f"| {side} | {name} | {cells} |")

    crops = sorted(
        {c for r in results for c in r.tree_value} | {c for r in results for c in r.equivalent_fee}
    )
    if crops:
        lines += [
            "",
            "## Ağaç değeri (gün 0, ADR-0008) ve ilan fiyatı (SIM)",
            "",
            "| Ürün | İlan fiyatı | " + " | ".join(r.label for r in results) + " |",
            "|---|---:|" + "---:|" * len(results),
        ]
        for c in crops:
            price = next((r.list_price[c] for r in results if c in r.list_price), None)
            cells = " | ".join(_sim(_mean(r.tree_value.get(c, []))) for r in results)
            lines.append(f"| {c} | {_sim(price)} | {cells} |")
        fee_kinds = [r for r in results if r.kind != "harvest_share"]
        lines += [
            "",
            "## Denk ücret (araştırma notu §3.4, ağaç başına SIM)",
            "",
            "Hak sahibinin %70 paya göre kazandığı payın beklenen değeri: "
            "(pay − %70) × E[verim] × kg değeri. "
            "Senaryodaki ücret bunun altındaysa sözleşme beklentide hak sahibinin lehinedir.",
            "",
            "| Ürün | " + " | ".join(f"{r.label}: denk · senaryo" for r in fee_kinds) + " |",
            "|---|" + "---:|" * len(fee_kinds),
        ]
        for c in crops:
            cells = " | ".join(
                f"{_sim(_mean(r.equivalent_fee.get(c, [])))} · {_sim(r.scenario_fee)}" for r in fee_kinds
            )
            lines.append(f"| {c} | {cells} |")
    return lines
