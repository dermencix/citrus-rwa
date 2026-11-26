"""Producer agreement comparison (M11.5): pairing, per-tree season values, the tail, the report."""

from typing import Any

import pytest

from citrus.plan import agreements

SIM = 10**18


def outcome(
    scenario: str, seed: int, *, fees: int = 0, forfeits: int = 0, share: int = 7000
) -> dict[str, Any]:
    """A run file as `Simulator.outcome` writes it, with two seasons of 4 trees (2 investors')."""
    return {
        "scenario": scenario,
        "seed": seed,
        "policy": {"kind": "naive"},
        "sale_order": "key",
        "investor_sim_change_wei": {"ayse": str(100 * SIM), "mehmet": str(-20 * SIM)},
        "investors_total_wei": str(80 * SIM),
        "producer_sim_change_wei": str(500 * SIM),
        "fees_paid_total_wei": str(fees * SIM),
        "forfeited_trees": forfeits,
        "forfeited_grams": forfeits * 30_000,
        "hal_sales_by_account": {"ayse": {"grams": 4_000, "paid_wei": "0"}, "producer": {"grams": 9_000}},
        "season_results": [
            {
                "season_id": 1,
                "trees": 4,
                "investor_trees": 2,
                "beneficiary_value_wei": str(1_000 * SIM),
                "producer_value_wei": str(600 * SIM),
                "fees_wei": str(fees * SIM),
                "forfeited_trees": forfeits,
            },
            {
                "season_id": 2,
                "trees": 4,
                "investor_trees": 2,
                "beneficiary_value_wei": str(200 * SIM),
                "producer_value_wei": str(200 * SIM),
                "fees_wei": "0",
                "forfeited_trees": 0,
            },
        ],
        "tree_value": {"WASHINGTON": {"mean_value_wei": str(900 * SIM), "list_price_wei": str(1200 * SIM)}},
        "equivalent_fee": {"WASHINGTON": {"fee_sim": 480.0 if share != 7000 else 0.0}},
        "agreement": {"beneficiary_share_bps": share, "fixed_fee_sim": fees // 2 or None},
    }


def runs(seeds: list[int]) -> list[dict[str, Any]]:
    out = []
    for s in seeds:
        out += [
            outcome("k", s),
            outcome("k-fixed", s, fees=900, share=10_000),
            outcome("k-hybrid", s, fees=400, forfeits=1, share=8_500),
        ]
    return out


def test_pairs_the_three_agreements_by_seed_and_names_what_is_missing() -> None:
    files = [*runs([42, 7]), outcome("k", 99), outcome("k-fixed", 99, fees=900, share=10_000)]
    files.append({**outcome("k", 5), "policy": {"kind": "optimizer"}})  # another comparison's run
    old = outcome("k", 3)
    del old["season_results"]  # written before M11.5
    results, missing = agreements.compare([*files, old], "k")
    assert [r.kind for r in results] == ["harvest_share", "fixed_fee", "hybrid"]
    assert results[0].seeds == [7, 42]
    assert missing == ["k-hybrid seed 99"]
    _, missing = agreements.compare(files, "k", seeds=[42, 1])
    assert missing == ["k seed 1", "k-fixed seed 1", "k-hybrid seed 1"]


def test_season_values_are_per_tree_and_net_of_fees() -> None:
    results, _ = agreements.compare(runs([42]), "k")
    share, fixed, hybrid = results
    # (1000 - 0) / 2 and 200 / 2 for the share; the fixed fee's 900 SIM moves from one side to the other.
    assert share.beneficiary_per_tree == [500.0, 100.0]
    assert fixed.beneficiary_per_tree == [50.0, 100.0]
    assert fixed.producer_per_tree == [(600 + 900) / 4, 50.0]
    assert (hybrid.fees_sim, hybrid.forfeited_trees, hybrid.forfeited_kg) == ([400.0], [1.0], [30.0])
    assert share.investor_hal_kg == [4.0]  # the producer's sales are not the investors'
    assert fixed.tree_value == {"WASHINGTON": [900.0]} and fixed.list_price == {"WASHINGTON": 1200.0}
    assert (fixed.scenario_fee, fixed.share_bps) == (450.0, 10_000)


def test_the_tail_is_the_mean_of_the_worst_tenth() -> None:
    assert agreements.tail_mean([]) is None
    assert agreements.tail_mean([5.0, 1.0, 3.0]) == 1.0  # at least one value
    values = [float(v) for v in range(1, 21)]  # 20 values: the worst 10% is the lowest two
    assert agreements.tail_mean(values) == pytest.approx(1.5)


def test_report_labels_the_simulation_and_shows_every_table() -> None:
    results, missing = agreements.compare([*runs([42, 7]), outcome("k", 99)], "k")
    lines = agreements.report_lines("k", results, missing)
    text = "\n".join(lines)
    assert "**simülasyon içinde**" in text and "Eşli seed: 7, 42." in text
    assert "Eksik koşular: k-fixed seed 99, k-hybrid seed 99." in text
    for heading in ("## Kim ne aldı", "## Risk", "## Ağaç değeri", "## Denk ücret"):
        assert heading in text
    assert "| WASHINGTON | 1.200 | 900 | 900 | 900 |" in lines
    assert "| WASHINGTON | 480 · 450 | 480 · 200 |" in lines
    empty = agreements.report_lines("k", agreements.compare([], "k")[0], [])
    assert empty[-1].startswith("Eşleşen koşu yok")
