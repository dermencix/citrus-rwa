"""Tree valuation (§11.3, ADR-0008): basis, flows, discounting and the report."""

from datetime import date

import numpy as np
import pytest

from citrus.plan import cvar, valuation
from citrus.simulation import model
from citrus.simulation.scenario import TreeSpec
from tests.plan.test_scenarios import build

TREE = TreeSpec(
    tree_id=1, orchard_id=1, crop_id=1, planting_year=2016, expected_yield_kg=80, bearing_phase=None
)


@pytest.fixture(scope="module")
def sset():
    from tests.plan.test_scenarios import weekly
    from tests.risk import synthetic

    archive = synthetic.archive(date(2015, 9, 1), date(2025, 8, 31), frost={date(2019, 12, 20): -6.0})
    return build(archive, weekly(date(2017, 9, 1), date(2025, 8, 31)))


def test_basis_is_the_risk_neutral_split(sset) -> None:
    b = valuation.basis(sset)
    # Without capacity limits the lambda = 0 LP puts everything on the best expected day.
    best = max(d.mean for d in cvar.day_stats(sset.r, sset.w))
    assert b.value_per_kg == pytest.approx(best, rel=1e-6)
    assert b.tail_per_kg <= b.value_per_kg
    assert b.scenarios == sset.r.shape[0]


def test_flows_follow_the_yield_model_until_max_age() -> None:
    seasons = [(y, 100 + 365 * (y - 2026), 7000) for y in range(2026, 2080)]
    flows = valuation.flows(TREE, seasons, value_per_kg=25.0, max_age=40)
    assert [f.marketing_year for f in flows] == list(range(2026, 2057))  # ages 10 .. 40
    for f in flows:
        grams = model.expected_tree_grams(TREE, f.marketing_year)
        assert f.grams == grams
        # floor(g * 7000 / 10000) grams at 25 SIM/kg = 25 * 10^15 wei per gram, exact
        assert f.net_wei == grams * 7000 // 10_000 * 25 * 10**15
    assert flows[0].grams == 80_000 and flows[-1].grams < flows[0].grams  # declines after 25


def test_alternate_bearing_and_share_per_season() -> None:
    tree = TreeSpec(1, 1, 5, 2014, 100, bearing_phase=0)
    flows = valuation.flows(tree, [(2026, 0, 7000), (2027, 365, 5000)], value_per_kg=10.0, max_age=40)
    assert [f.grams for f in flows] == [125_000, 75_000]  # on year x1.25, off year x0.75
    assert flows[1].net_wei == 75_000 * 5000 // 10_000 * 10**16


def test_present_value_discounts_from_today() -> None:
    flows = [valuation.Flow(2026, 365, 1000, 10**21), valuation.Flow(2027, 730, 1000, 10**21)]
    assert valuation.discount(365, 0, 0.08) == pytest.approx(1.08 ** (-365 / 365.25))
    assert valuation.discount(10, 20, 0.08) == 1.0  # already due: face value
    pv = valuation.present_value(flows, 0, 0.08)
    expected = sum(10**21 * 1.08 ** (-d / 365.25) for d in (365, 730))
    assert pv == pytest.approx(expected, rel=1e-12)
    # A higher rate gives a lower value; a later day gives a higher one.
    assert valuation.present_value(flows, 0, 0.12) < pv < valuation.present_value(flows, 0, 0.04)
    assert valuation.present_value(flows, 300, 0.08) > pv


def test_stored_rows_round_trip() -> None:
    flows = valuation.flows(TREE, [(2026, 151, 7000)], value_per_kg=26.175754, max_age=40)
    rows = [[f.marketing_year, f.day, f.grams, str(f.net_wei)] for f in flows]
    assert valuation.flows_of(rows) == flows


def test_report_compares_value_with_the_market() -> None:
    flows = [valuation.flows(TREE, [(2026, 151, 7000)], value_per_kg=20.0, max_age=40)]
    row = valuation.crop_value(
        "WASHINGTON", (0, date(2024, 9, 1), 2026, 20.0, 12.0), flows, [0.04, 0.08], [1000.0], []
    )
    assert row.mean_value[0.08] == pytest.approx(56_000 * 20 / 1000 * 1.08 ** (-151 / 365.25), rel=1e-9)
    lines = valuation.report_lines(0.08, 40, [row])
    assert "%4 · %8" in lines[4] and "WASHINGTON" in lines[-1] and "1.000" in lines[-1]
    assert f"{row.mean_value[0.08] / 1000:.1f}×" in lines[-1]
    assert np.isfinite(row.mean_value[0.04]) and row.sale_price is None


def test_a_service_fee_is_discounted_from_its_own_day() -> None:
    """M11 (ADR-0013): share at the cash day minus the fee at the plan deadline; can go negative."""
    fee = 450 * 10**18
    flows = valuation.flows(TREE, [(2026, 151, 10_000, fee, 80)], value_per_kg=20.0, max_age=40)
    [f] = flows
    assert (f.grams, f.net_wei, f.fee_wei, f.fee_day) == (80_000, 80_000 * 20 * 10**15, fee, 80)
    share = 80_000 * 20 * 10**15 * 1.08 ** (-151 / 365.25)
    paid = fee * 1.08 ** (-80 / 365.25)
    assert valuation.present_value(flows, 0, 0.08) == pytest.approx(share - paid, rel=1e-12)
    # No fee charged: the old 3-item seasons and a zero fee give the same flow.
    assert valuation.flows(TREE, [(2026, 151, 10_000, 0, 80)], value_per_kg=20.0, max_age=40) == (
        valuation.flows(TREE, [(2026, 151, 10_000)], value_per_kg=20.0, max_age=40)
    )
    # A fee above the share's value makes the tree worth less than nothing, rounded down.
    costly = valuation.flows(TREE, [(2026, 151, 10_000, 10**24, 80)], value_per_kg=20.0, max_age=40)
    assert valuation.present_value(costly, 0, 0.08) < 0


def test_stored_rows_keep_their_shape_and_carry_the_fee() -> None:
    plain = valuation.flows(TREE, [(2026, 151, 7000)], value_per_kg=20.0, max_age=40)
    with_fee = valuation.flows(TREE, [(2026, 151, 8500, 225 * 10**18, 80)], value_per_kg=20.0, max_age=40)
    assert len(plain[0].row()) == 4  # as stored before M11
    assert with_fee[0].row()[4:] == [str(225 * 10**18), 80]
    assert valuation.flows_of([f.row() for f in plain + with_fee]) == plain + with_fee
