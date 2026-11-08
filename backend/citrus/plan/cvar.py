"""Expected revenue and CVaR of a harvest split, and the Rockafellar-Uryasev LP (ADR-0006).

Revenue matrix `r` is (S, m): revenue of 1 kg of expected harvest picked on window day t in
scenario s, scenario weights `w` (S,) sum to 1. A split `x` (m,) is the share of the trees on each
day, so the scenario revenue is R_s = sum_t r[s, t] x_t.

Sign convention: the design doc (§11.3) maximizes E[R] - lambda * CVaR_alpha(-R). CVaR of the loss -R
is minus the mean revenue of the worst (1 - alpha) tail, so reports show that tail mean ("worst 10%
average revenue" for alpha = 0.9), which is in the same unit as E[R] and easier to read.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from scipy.optimize import linprog

LAMBDAS: tuple[float, ...] = (0.0, 0.25, 0.5, 1.0, 2.0)
ALPHAS: tuple[float, ...] = (0.9, 0.95)
LOSS_SURVIVAL = 0.9  # "a loss": less than 90% of the fruit left on the day


def _weights(w: np.ndarray | None, s: int) -> np.ndarray:
    if w is None:
        return np.full(s, 1.0 / s)
    w = np.asarray(w, dtype=float)
    if w.shape != (s,) or np.any(w < 0) or not np.isclose(w.sum(), 1.0):
        raise ValueError("weights must be non-negative, one per scenario, and sum to 1")
    return w


def tail_mean(values: np.ndarray, w: np.ndarray | None, alpha: float) -> float:
    """Mean of the worst (1 - alpha) probability mass of `values` (revenue): -CVaR_alpha(-values).

    Exact for discrete distributions: the scenario at the alpha-quantile enters with the fraction
    of its weight that falls in the tail.
    """
    if not 0 <= alpha < 1:
        raise ValueError("alpha must be in [0, 1)")
    v = np.asarray(values, dtype=float)
    weights = _weights(w, v.shape[0])
    order = np.argsort(v, kind="stable")
    tail = 1.0 - alpha
    taken = 0.0
    total = 0.0
    for i in order:
        share = min(weights[i], tail - taken)
        if share <= 0:
            break
        total += share * float(v[i])
        taken += share
    return float(total / tail)


@dataclass(frozen=True)
class DayStat:
    index: int  # window day index
    mean: float  # E[R(t)]
    tail90: float  # mean of the worst 10% (alpha 0.9)
    tail95: float  # mean of the worst 5%
    p_loss: float  # P(survival < LOSS_SURVIVAL)


def day_stats(r: np.ndarray, w: np.ndarray | None, survival: np.ndarray | None = None) -> list[DayStat]:
    """Per window day: E[R(t)], worst-tail means and the chance of losing more than 10% of the fruit.
    `survival` (S, m) is optional; without it p_loss is 0."""
    s, m = r.shape
    weights = _weights(w, s)
    out = []
    for t in range(m):
        col = r[:, t]
        p_loss = 0.0 if survival is None else float(weights @ (survival[:, t] < LOSS_SURVIVAL))
        out.append(
            DayStat(
                index=t,
                mean=float(weights @ col),
                tail90=tail_mean(col, weights, 0.9),
                tail95=tail_mean(col, weights, 0.95),
                p_loss=p_loss,
            )
        )
    return out


@dataclass(frozen=True)
class Split:
    x: np.ndarray  # (m,) share per window day, sums to 1
    mean: float  # E[R]
    tail: float  # mean of the worst (1 - alpha) tail
    objective: float  # mean + lam * tail
    lam: float
    alpha: float
    lp_value: float = float("nan")  # the LP's own optimum (solve only), equal to `objective`


def evaluate(r: np.ndarray, w: np.ndarray | None, x: np.ndarray, lam: float, alpha: float) -> Split:
    weights = _weights(w, r.shape[0])
    revenue = r @ x
    mean = float(weights @ revenue)
    tail = tail_mean(revenue, weights, alpha)
    return Split(x=x, mean=mean, tail=tail, objective=mean + lam * tail, lam=lam, alpha=alpha)


def solve(
    r: np.ndarray,
    w: np.ndarray | None = None,
    *,
    alpha: float = 0.9,
    lam: float = 0.5,
    cap: Sequence[float] | np.ndarray | None = None,
) -> Split:
    """max_x E[R] - lam * CVaR_alpha(-R) s.t. sum x = 1, 0 <= x_t <= cap_t (Rockafellar-Uryasev).

    Variables [x (m), z (1), u (S)]; z is the loss VaR, u_s >= -R_s - z the excess loss.
    minimize  -sum_s w_s R_s + lam * (z + sum_s w_s u_s / (1 - alpha)).
    """
    r = np.asarray(r, dtype=float)
    s, m = r.shape
    if lam < 0:
        raise ValueError("lambda must be >= 0")
    if not 0 <= alpha < 1:
        raise ValueError("alpha must be in [0, 1)")
    weights = _weights(w, s)
    upper = np.ones(m) if cap is None else np.minimum(1.0, np.asarray(cap, dtype=float))
    if upper.shape != (m,) or np.any(upper < 0):
        raise ValueError("cap must be one non-negative value per day")
    if upper.sum() < 1 - 1e-9:
        raise ValueError("not enough capacity in the window for the whole harvest")

    c = np.concatenate([-(weights @ r), [lam], lam * weights / (1 - alpha)])
    # -R_s - z - u_s <= 0
    a_ub = np.hstack([-r, -np.ones((s, 1)), -np.eye(s)])
    b_ub = np.zeros(s)
    a_eq = np.concatenate([np.ones(m), [0.0], np.zeros(s)])[None, :]
    bounds = [(0.0, float(u)) for u in upper] + [(None, None)] + [(0.0, None)] * s
    res = linprog(c, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=[1.0], bounds=bounds, method="highs")
    if res.status != 0:
        raise RuntimeError(f"harvest split LP failed: {res.message}")
    x = np.clip(res.x[:m], 0.0, None)
    x = x / x.sum()
    return replace(evaluate(r, weights, x, lam, alpha), lp_value=float(-res.fun))


def frontier(
    r: np.ndarray,
    w: np.ndarray | None = None,
    *,
    alpha: float = 0.9,
    lambdas: Sequence[float] = LAMBDAS,
    cap: Sequence[float] | np.ndarray | None = None,
) -> list[Split]:
    """The mean-CVaR trade-off: one optimal split per lambda."""
    return [solve(r, w, alpha=alpha, lam=lam, cap=cap) for lam in lambdas]
