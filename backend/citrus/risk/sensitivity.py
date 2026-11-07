"""Which rule parameter matters: one-at-a-time sweeps (tornado) and variance-based Sobol indices.

Sobol indices use Saltelli's A/B/AB_i sampling with the Saltelli (2010) first-order and Jansen
total-order estimators, in plain numpy (SALib would pull in pandas and matplotlib). The estimator is
checked against the Ishigami function's analytic indices in the tests.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

import numpy as np
from numpy.random import Generator

from citrus.risk import rules
from citrus.risk.params import INTEGER, RiskParams, bounds


def with_values(p: RiskParams, names: Sequence[str], values: Sequence[float]) -> RiskParams:
    update = {n: (round(v) if n in INTEGER else float(v)) for n, v in zip(names, values, strict=True)}
    return replace(p, **update)


def outcome(
    p: RiskParams, temps: np.ndarray, rain: np.ndarray, window_start: int, base_grades: np.ndarray
) -> float:
    """Quality-weighted share of the crop kept when harvest is spread evenly over the window,
    averaged over the years in `temps`/`rain` (1 = no loss, all grade A)."""
    path = rules.path(p, temps, rain, window_start, base_grades, rain_block_mm=math.inf)
    return float(path.value().mean())


@dataclass(frozen=True)
class TornadoBar:
    name: str
    low: float  # parameter value
    high: float
    at_low: float  # outcome
    at_high: float

    @property
    def swing(self) -> float:
        return abs(self.at_high - self.at_low)


def tornado(p: RiskParams, names: Sequence[str], f: Callable[[RiskParams], float]) -> list[TornadoBar]:
    bars = []
    for name in names:
        lo, hi = bounds(p, name)
        bars.append(
            TornadoBar(name, lo, hi, f(with_values(p, [name], [lo])), f(with_values(p, [name], [hi])))
        )
    return sorted(bars, key=lambda b: (-b.swing, b.name))


@dataclass(frozen=True)
class SobolResult:
    names: tuple[str, ...]
    first: np.ndarray  # S1
    total: np.ndarray  # ST
    variance: float
    evaluations: int


def sobol(
    f: Callable[[np.ndarray], np.ndarray],
    ranges: Sequence[tuple[float, float]],
    n: int,
    rng: Generator,
    names: Sequence[str] | None = None,
) -> SobolResult:
    """`f` maps an (N, k) matrix of inputs to (N,) outputs; inputs are uniform on `ranges`."""
    k = len(ranges)
    lo = np.array([r[0] for r in ranges])
    span = np.array([r[1] - r[0] for r in ranges])
    a = lo + span * rng.random((n, k))
    b = lo + span * rng.random((n, k))
    fa, fb = f(a), f(b)
    # Centering leaves the estimators unbiased but removes the mean's noise from S1, which dominates
    # when the output's mean is large next to its spread (as here: ~0.87 vs a variance of ~1e-4).
    mean = float(np.mean(np.concatenate([fa, fb])))
    fa, fb = fa - mean, fb - mean
    variance = float(np.var(np.concatenate([fa, fb])))
    first, total = np.zeros(k), np.zeros(k)
    for i in range(k):
        ab = a.copy()
        ab[:, i] = b[:, i]
        fab = f(ab) - mean
        if variance > 0:
            first[i] = float(np.mean(fb * (fab - fa)) / variance)
            total[i] = float(0.5 * np.mean((fa - fab) ** 2) / variance)
    return SobolResult(
        names=tuple(names or [f"x{i}" for i in range(k)]),
        first=first,
        total=total,
        variance=variance,
        evaluations=n * (k + 2),
    )


def ishigami(x: np.ndarray, a: float = 7.0, b: float = 0.1) -> np.ndarray:
    """Test function on [-pi, pi]^3 with known indices: S1 = (0.314, 0.442, 0), ST = (0.558, 0.442, 0.244)."""
    return np.sin(x[:, 0]) + a * np.sin(x[:, 1]) ** 2 + b * x[:, 2] ** 4 * np.sin(x[:, 0])


def model_sobol(
    p: RiskParams, names: Sequence[str], g: Callable[[RiskParams], float], n: int, rng: Generator
) -> SobolResult:
    ranges = [bounds(p, name) for name in names]

    def f(x: np.ndarray) -> np.ndarray:
        return np.array([g(with_values(p, names, row)) for row in x])

    return sobol(f, ranges, n, rng, names)
