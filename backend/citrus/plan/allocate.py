"""From a fractional split to whole trees per day (ADR-0006).

A tree is harvested on one day (`chooseHarvestDay` per tree), so a beneficiary's split x over the
window becomes tree counts: largest remainder on n * x, never above a day's free capacity, ties to
the earlier day. Deterministic, and the counts always sum to n.
"""

import math
from collections.abc import Sequence

import numpy as np


def trees_per_day(x: Sequence[float] | np.ndarray, n: int, free: Sequence[int]) -> list[int]:
    if n < 0:
        raise ValueError("n must be >= 0")
    if len(x) != len(free):
        raise ValueError("x and free must have one value per day")
    if sum(free) < n:
        raise ValueError("not enough free capacity for the trees")
    want = [max(0.0, float(v)) * n for v in x]
    counts = [min(math.floor(v + 1e-9), f) for v, f in zip(want, free, strict=True)]
    left = n - sum(counts)
    if left < 0:
        raise ValueError("the split asks for more trees than n")
    while left > 0:  # one tree at a time to the day furthest below its target (capped days skipped)
        i = min((i for i in range(len(x)) if counts[i] < free[i]), key=lambda i: (counts[i] - want[i], i))
        counts[i] += 1
        left -= 1
    return counts


def assign(trees: Sequence[int], days: Sequence[int], counts: Sequence[int]) -> dict[int, int]:
    """Trees (in the given order) to days (in order), `counts[i]` trees on `days[i]`."""
    if sum(counts) != len(trees):
        raise ValueError("counts must add up to the number of trees")
    out: dict[int, int] = {}
    it = iter(trees)
    for day, k in zip(days, counts, strict=True):
        for _ in range(k):
            out[next(it)] = day
    return out
