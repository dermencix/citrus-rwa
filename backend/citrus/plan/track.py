"""What each window day really brought, once a season is over (M6.4 tracking, ADR-0007).

Written only after the season is finalized, so the API never shows the future. The value of a day
is the revenue of 1 kg of expected harvest assigned to it in the simulated world: the realized M6.2
path (rain moves the pick to the next harvestable day, or a wet pick on the last day) times the
season's reference prices of the actual pick day. Same unit as the recommendation (SIM per kg).
"""

from collections.abc import Mapping, Sequence

import numpy as np

from citrus.plan.scenarios import picked
from citrus.risk import rules

WEI_PER_SIM = 10**18
GRAMS_PER_KG = 1000
GRADES = (1, 2, 3)


def price_matrix(prices: Mapping[tuple[int, int], int], days: Sequence[int]) -> np.ndarray:
    """(m, 3) SIM per kg for grades A, B, C from wei-per-gram prices keyed (day, grade)."""
    return np.array(
        [[prices[(d, g)] * GRAMS_PER_KG / WEI_PER_SIM for g in GRADES] for d in days], dtype=float
    )


def realized_values(real: rules.Path, prices: np.ndarray) -> np.ndarray:
    """(m,) value of 1 expected kg assigned to each window day; `real` is a one-year path (Y = 1)."""
    if real.survival.shape[0] != 1:
        raise ValueError("realized_values needs a single path")
    survival, grades, moved = picked(real)
    at_pick = prices[moved[0]]  # (m, 3)
    return survival[0] * np.einsum("mg,mg->m", grades[0], at_pick)
