from citrus.plan import compare

WEI = 10**18


def outcome(seed: int, kind: str, investors: int, harvested: int) -> dict:
    return {
        "seed": seed,
        "policy": {"kind": kind, "lam": 0.5, "alpha": 0.9},
        "investors_total_wei": str(investors * WEI),
        "investor_hal_revenue_wei": str(investors * WEI),
        "hal_paid_wei": str(2 * investors * WEI),
        "harvested_grams": harvested,
        "wasted_grams": 0,
        "postponements": 1,
        "by_crop": {"X": {"grams": harvested, "a": harvested // 2, "b": harvested // 2, "c": 0}},
    }


def test_pairs_match_seeds_and_report_differences() -> None:
    outs = [
        outcome(1, "naive", 100, 10_000),
        outcome(1, "optimizer", 130, 12_000),
        outcome(2, "naive", 100, 10_000),
        outcome(2, "optimizer", 90, 9_000),
        outcome(3, "naive", 100, 10_000),  # no optimizer run: left out
    ]
    ps = compare.pairs(outs)
    assert [p.seed for p in ps] == [1, 2]
    assert ps[0].diff("investors_sim") == 30
    assert ps[1].diff("harvested_kg") == -1
    lines = compare.report_lines("test", ps)
    row = next(line for line in lines if line.startswith("| Yatırımcıların SIM değişimi"))
    assert "+10" in row and "-10" in row and "+30" in row
    assert compare.report_lines("test", [])[-1].startswith("Eşleşen koşu yok")
