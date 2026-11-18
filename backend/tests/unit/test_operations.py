"""Operational measures of a simulation run (operations.py, M4 review)."""

from citrus.simulation import operations


def test_weighted_quantile_follows_the_weights() -> None:
    pairs = [(1, 10), (5, 80), (20, 10)]
    assert operations.weighted_quantile(pairs, 0.1) == 1
    assert operations.weighted_quantile(pairs, 0.5) == 5
    assert operations.weighted_quantile(pairs, 0.9) == 5
    assert operations.weighted_quantile(pairs, 0.95) == 20
    assert operations.weighted_quantile([], 0.5) is None
    assert operations.weighted_quantile([(3, 0)], 0.5) is None


def test_wait_stats_weigh_by_grams() -> None:
    stats = operations.wait_stats([(0, 300), (4, 100), (10, 0)])
    assert stats == {"mean": 1.0, "p50": 0, "p90": 4, "max": 4}  # a zero-gram sale does not count
    assert operations.wait_stats([]) == {"mean": None, "p50": None, "p90": None, "max": None}


def test_losses_add_up() -> None:
    ops = operations.build(
        seasons={"planned": 3, "opened": 3, "started": 3, "finalized": 2},
        harvested=10_000,
        claimed=9_000,
        hal_sold=5_000,
        hal_unsold={"quota": 300, "budget": 200},
        expired_waiting=500,
        expired_other=700,
        kept_consumed=900,
        waits=[(2, 5_000)],
    )
    loss = ops["losses"]
    assert loss["unclaimed_grams"] == 1_000
    assert loss["lost_grams"] == 1_000 + 500 + 700
    assert loss["lost_share"] == 0.22
    assert loss["unclaimed_share"] == 0.1
    assert loss["expired_share"] == 0.12
    assert ops["hal"]["unsold_grams"] == {"quota": 300, "budget": 200, "not_buying": 0, "other": 0}
    assert ops["consumed"] == {"hal_grams": 5_000, "kept_grams": 900, "share": 0.59}  # not a loss
    assert ops["seasons"]["finalized"] == 2
    lines = operations.summary_lines(ops)
    assert lines[0].startswith("sezonlar: planlanan 3, açılan 3")
    assert "%22.0" in lines[-1]


def test_empty_run_has_no_shares() -> None:
    ops = operations.build(
        seasons={"planned": 1, "opened": 0, "started": 0, "finalized": 0},
        harvested=0,
        claimed=0,
        hal_sold=0,
        hal_unsold={},
        expired_waiting=0,
        expired_other=0,
        kept_consumed=0,
        waits=[],
    )
    assert ops["losses"]["lost_share"] is None
    assert "kayıp: -" in operations.summary_lines(ops)[-1]
