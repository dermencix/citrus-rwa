"""Operational measures of a simulation run (M4 review): how far the run got, what the Hal turned
away and why, how long sellers waited and how much of the harvest was lost.

Pure functions over counters the runner keeps. Nothing here enters the summary hash; the measures
go to `simulation_runs.summary["operations"]` and the run file in `data/plan/runs/`."""

from collections.abc import Iterable, Mapping
from typing import Any

# Why grams waiting for the Hal were not bought, by the last reason they were turned away.
HAL_BLOCK_REASONS = ("quota", "budget", "not_buying", "other")


def weighted_quantile(values: Iterable[tuple[int, int]], q: float) -> int | None:
    """The smallest value v such that at least a share `q` of the weight is at or below v.
    `values` are (value, weight) pairs; None when there is no weight."""
    pairs = sorted((v, w) for v, w in values if w > 0)
    total = sum(w for _, w in pairs)
    if total == 0:
        return None
    seen = 0
    for v, w in pairs:
        seen += w
        if seen * 1.0 >= q * total:
            return v
    return pairs[-1][0]


def wait_stats(waits: Iterable[tuple[int, int]]) -> dict[str, float | int | None]:
    """Days from joining the Hal queue to the sale, weighted by the grams sold."""
    pairs = [(d, g) for d, g in waits if g > 0]
    grams = sum(g for _, g in pairs)
    return {
        "mean": round(sum(d * g for d, g in pairs) / grams, 2) if grams else None,
        "p50": weighted_quantile(pairs, 0.5),
        "p90": weighted_quantile(pairs, 0.9),
        "max": max((d for d, _ in pairs), default=None),
    }


def share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def build(
    *,
    seasons: Mapping[str, int],
    harvested: int,
    claimed: int,
    hal_sold: int,
    hal_unsold: Mapping[str, int],
    expired_waiting: int,
    expired_other: int,
    kept_consumed: int,
    waits: Iterable[tuple[int, int]],
) -> dict[str, Any]:
    """The run's operational report. `claimed` <= `harvested`; what was never claimed is lost once
    its lot expires (or still claimable in a run stopped with `--until`). The kept share (neither
    sold to the Hal nor listed) counts as the holder's own consumption, not a loss, although the
    chain burns it at expiry and its stock books show it as waste."""
    unclaimed = harvested - claimed
    lost = unclaimed + expired_waiting + expired_other
    return {
        "seasons": dict(seasons),
        "hal": {
            "sold_grams": hal_sold,
            # Expired while waiting for the Hal, by the last reason the Hal turned it away.
            "unsold_grams": {r: int(hal_unsold.get(r, 0)) for r in HAL_BLOCK_REASONS},
            "wait_days": wait_stats(waits),
        },
        "consumed": {
            "hal_grams": hal_sold,
            "kept_grams": kept_consumed,  # the holder's own consumption (report only)
            "share": share(hal_sold + kept_consumed, harvested),
        },
        "losses": {
            "harvested_grams": harvested,
            "unclaimed_grams": unclaimed,
            "expired_waiting_for_hal_grams": expired_waiting,
            "expired_other_grams": expired_other,  # listed on the market, unsold, then expired
            "lost_grams": lost,
            "lost_share": share(lost, harvested),
            "unclaimed_share": share(unclaimed, harvested),
            "expired_share": share(expired_waiting + expired_other, harvested),
        },
    }


def summary_lines(ops: Mapping[str, Any]) -> list[str]:
    """Turkish one-liners for `citrus simulate`."""
    s, hal, loss = ops["seasons"], ops["hal"], ops["losses"]
    unsold = hal["unsold_grams"]
    wait = hal["wait_days"]

    def pct(x: float | None) -> str:
        return "-" if x is None else f"%{x * 100:.1f}"

    return [
        f"sezonlar: planlanan {s['planned']}, açılan {s['opened']}, hasadı başlayan {s['started']}, "
        f"kapanan {s['finalized']}",
        f"Hal: satılan {hal['sold_grams'] / 1000:,.1f} kg; satılamadan çürüyen kota "
        f"{unsold['quota'] / 1000:,.1f} kg, bütçe {unsold['budget'] / 1000:,.1f} kg, "
        f"almıyor {unsold['not_buying'] / 1000:,.1f} kg, diğer {unsold['other'] / 1000:,.1f} kg",
        f"Hal'de bekleme (gün, grama göre): ortalama {wait['mean']}, p50 {wait['p50']}, "
        f"p90 {wait['p90']}, en çok {wait['max']}",
        f"tüketim: {pct(ops['consumed']['share'])} (Hal {hal['sold_grams'] / 1000:,.1f} kg, elde tüketilen "
        f"{ops['consumed']['kept_grams'] / 1000:,.1f} kg)",
        f"kayıp: {pct(loss['lost_share'])} (claim edilmeyen {pct(loss['unclaimed_share'])}, "
        f"süresi dolan {pct(loss['expired_share'])})",
    ]
