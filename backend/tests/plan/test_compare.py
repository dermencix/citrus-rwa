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
    assert not any(line.startswith("| Kayıp payı") for line in lines)  # old run files: no column


def operations(lost: float, consumed: float, quota_kg: int, wait: float | None) -> dict:
    return {
        "hal": {"unsold_grams": {"quota": quota_kg * 1000}, "wait_days": {"mean": wait}},
        "consumed": {"share": consumed},
        "losses": {"lost_share": lost},
    }


def test_operational_measures_are_compared_when_every_run_has_them() -> None:
    naive = outcome(1, "naive", 100, 10_000) | {"operations": operations(0.3, 0.7, 200, 6.5)}
    opt = outcome(1, "optimizer", 130, 12_000) | {"operations": operations(0.25, 0.75, 150, 4.0)}
    ps = compare.pairs([naive, opt])
    assert round(ps[0].diff("lost_share"), 4) == -0.05
    assert ps[0].diff("hal_quota_unsold_kg") == -50
    lines = compare.report_lines("test", ps)
    assert next(line for line in lines if line.startswith("| Kayıp payı")).count("-5.0%") == 4
    assert any(line.startswith("| Hal'de ortalama bekleme (gün) | -2.5 |") for line in lines)
    assert any(line.startswith("| 1 | naive |") and "30.0%" in line for line in lines)
    # One run without them: the columns are left out rather than compared with zeros.
    mixed = compare.pairs([naive, outcome(1, "optimizer", 130, 12_000)])
    assert not any(line.startswith("| Kayıp payı") for line in compare.report_lines("test", mixed))
