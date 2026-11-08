import itertools

import numpy as np
import pytest

from citrus.plan import allocate, cvar


def test_tail_mean_matches_hand_computed_values() -> None:
    v = np.array([10.0, 0.0, 5.0, 20.0])
    assert cvar.tail_mean(v, None, 0.75) == pytest.approx(0.0)  # worst 25% = one scenario
    assert cvar.tail_mean(v, None, 0.5) == pytest.approx(2.5)  # worst two
    # the quantile scenario enters with part of its weight: worst 30% = 0 (0.25) + 5 (0.05)
    assert cvar.tail_mean(v, None, 0.7) == pytest.approx((0.25 * 0 + 0.05 * 5) / 0.3)
    w = np.array([0.1, 0.1, 0.4, 0.4])
    assert cvar.tail_mean(v, w, 0.9) == pytest.approx(0.0)
    assert cvar.tail_mean(v, None, 0.0) == pytest.approx(v.mean())


def test_one_scenario_picks_the_best_day_for_any_lambda() -> None:
    r = np.array([[1.0, 3.0, 2.0]])
    for lam in cvar.LAMBDAS:
        split = cvar.solve(r, lam=lam)
        assert split.x == pytest.approx([0, 1, 0])


def test_lambda_zero_picks_the_highest_mean_day() -> None:
    rng = np.random.default_rng(1)
    r = rng.uniform(0.5, 1.5, size=(40, 6))
    split = cvar.solve(r, lam=0.0)
    assert int(np.argmax(split.x)) == int(np.argmax(r.mean(axis=0)))
    assert split.x.max() == pytest.approx(1.0)


def test_risk_aversion_moves_to_the_safe_day() -> None:
    # day 0 pays 1.0 for sure; day 1 pays 1.5 or 0.6 (mean 1.05)
    r = np.array([[1.0, 1.5], [1.0, 0.6]])
    assert cvar.solve(r, lam=0.0, alpha=0.5).x == pytest.approx([0, 1])
    # mean = 1 + 0.05 x, worst half = 1 - 0.4 x: with lambda 1 the objective falls in x
    assert cvar.solve(r, lam=1.0, alpha=0.5).x == pytest.approx([1, 0])


def test_anticorrelated_days_are_split_half_and_half() -> None:
    r = np.array([[2.0, 0.0], [0.0, 2.0]])
    split = cvar.solve(r, lam=0.5, alpha=0.9)
    assert split.x == pytest.approx([0.5, 0.5])
    assert split.mean == pytest.approx(1.0)
    assert split.tail == pytest.approx(1.0)  # analytic: both scenarios pay 1
    single = cvar.evaluate(r, None, np.array([1.0, 0.0]), 0.5, 0.9)
    assert single.tail == pytest.approx(0.0)


def test_lp_optimum_equals_the_recomputed_objective() -> None:
    rng = np.random.default_rng(7)
    r = rng.lognormal(0.0, 0.3, size=(60, 8))
    for lam in cvar.LAMBDAS:
        for alpha in cvar.ALPHAS:
            split = cvar.solve(r, lam=lam, alpha=alpha)
            assert split.lp_value == pytest.approx(split.objective, rel=1e-7)


def test_lp_matches_brute_force_on_a_simplex_grid() -> None:
    rng = np.random.default_rng(3)
    r = rng.lognormal(0.0, 0.4, size=(25, 3))
    steps = 50
    for lam in (0.0, 0.5, 2.0):
        best = -np.inf
        for i, j in itertools.product(range(steps + 1), repeat=2):
            if i + j > steps:
                continue
            x = np.array([i, j, steps - i - j]) / steps
            best = max(best, cvar.evaluate(r, None, x, lam, 0.9).objective)
        split = cvar.solve(r, lam=lam, alpha=0.9)
        assert split.objective >= best - 1e-9
        assert split.objective - best < 0.02


def test_capacity_binds() -> None:
    r = np.array([[3.0, 1.0]])
    assert cvar.solve(r, cap=[0.4, 1.0]).x == pytest.approx([0.4, 0.6])
    with pytest.raises(ValueError, match="capacity"):
        cvar.solve(r, cap=[0.4, 0.4])


def test_frontier_trades_mean_for_tail() -> None:
    rng = np.random.default_rng(11)
    base = rng.lognormal(0.0, 0.1, size=(80, 1))
    risky = base * rng.lognormal(0.1, 0.6, size=(80, 5))
    r = np.hstack([base, risky])
    points = cvar.frontier(r)
    means = [p.mean for p in points]
    tails = [p.tail for p in points]
    assert all(a >= b - 1e-9 for a, b in itertools.pairwise(means))
    assert all(a <= b + 1e-9 for a, b in itertools.pairwise(tails))


def test_day_stats() -> None:
    r = np.array([[1.0, 4.0], [3.0, 0.0]])
    survival = np.array([[1.0, 0.5], [0.95, 0.95]])
    stats = cvar.day_stats(r, None, survival)
    assert stats[0].mean == pytest.approx(2.0)
    assert stats[1].tail90 == pytest.approx(0.0)
    assert stats[1].p_loss == pytest.approx(0.5)
    assert stats[0].p_loss == pytest.approx(0.0)


def test_trees_per_day_sums_and_respects_capacity() -> None:
    assert allocate.trees_per_day([0.5, 0.5], 3, [3, 3]) == [2, 1]  # tie goes to the earlier day
    assert allocate.trees_per_day([1.0, 0.0, 0.0], 4, [2, 1, 5]) == [2, 1, 1]
    assert allocate.trees_per_day([0.2, 0.3, 0.5], 10, [9, 9, 9]) == [2, 3, 5]
    assert allocate.trees_per_day([0.0, 0.0], 0, [0, 0]) == [0, 0]
    rng = np.random.default_rng(5)
    for _ in range(200):
        m = int(rng.integers(1, 8))
        free = rng.integers(0, 4, size=m).tolist()
        n = int(rng.integers(0, sum(free) + 1))
        x = rng.dirichlet(np.ones(m))
        counts = allocate.trees_per_day(x, n, free)
        assert sum(counts) == n
        assert all(0 <= c <= f for c, f in zip(counts, free, strict=True))
        assert counts == allocate.trees_per_day(x, n, free)
    with pytest.raises(ValueError):
        allocate.trees_per_day([1.0], 3, [2])


def test_assign_keeps_order() -> None:
    assert allocate.assign([5, 7, 9], [10, 11, 12], [1, 0, 2]) == {5: 10, 7: 12, 9: 12}
