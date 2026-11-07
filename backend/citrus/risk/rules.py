"""The harvest-day rules on arrays (ADR-0005). Pure numpy, vectorized over a leading axis of years
so that the climatology and the sensitivity analysis run thousands of paths quickly.

Inputs per path: the local days from the fruit's exposure start to the end of the harvest window,
each with 24 hourly reanalysis temperatures (NaN where missing) and the day's rain. Day `t`'s frost
is its night (local hours 0-23 of that date), so a harvest on `t` already carries `t`'s frost.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from citrus.risk.params import GRADE_VALUE, MAX_QUALITY_DAMAGE, MAX_TOTAL_LOSS, RiskParams

DRY_MM = 1.0  # a day below this counts as dry for the cracking rule


@dataclass(frozen=True)
class Path:
    """Per window day (last axis): what is left, its grade mix, and whether harvest is possible."""

    survival: np.ndarray  # (Y, m) share of the season's fruit still there on day t
    grades: np.ndarray  # (Y, m, 3) P(A), P(B), P(C) of a harvest on day t
    harvestable: np.ndarray  # (Y, m) bool, False on rain days
    frost_dh: np.ndarray  # (Y, m) degree-hours below the threshold in the night of day t
    cracked: np.ndarray  # (Y, m) bool, a cracking event on day t

    def value(self) -> np.ndarray:
        """Quality-weighted share per day: survival * sum(P(grade) * value(grade)), (Y, m)."""
        return self.survival * (self.grades @ np.asarray(GRADE_VALUE))


def degree_hours(temps: np.ndarray, p: RiskParams) -> np.ndarray:
    """sum over hours of max(0, t_crit - (T + grid_bias)), (Y, n)."""
    below = (p.t_crit - p.grid_bias) - temps
    return np.nansum(np.clip(below, 0.0, None), axis=-1)


def cracking_events(rain: np.ndarray, p: RiskParams) -> np.ndarray:
    """Day i is an event when rain over i-2..i reaches `crack_rain_mm` (first day it does) after at
    least `crack_dry_days` dry days ending at i-3. (Y, n) bool."""
    y, n = rain.shape
    events = np.zeros((y, n), dtype=bool)
    if p.crack_loss <= 0:
        return events
    dry = rain < DRY_MM
    run = np.zeros((y, n), dtype=np.int64)  # dry days ending at i
    for i in range(n):
        run[:, i] = np.where(dry[:, i], (run[:, i - 1] if i else 0) + 1, 0)
    csum = np.concatenate([np.zeros((y, 1)), np.cumsum(rain, axis=1)], axis=1)
    for i in range(3, n):
        three = csum[:, i + 1] - csum[:, i - 2]
        before = csum[:, i] - csum[:, i - 3]  # the 3 days ending at i-1
        events[:, i] = (
            (three >= p.crack_rain_mm) & (before < p.crack_rain_mm) & (run[:, i - 3] >= p.crack_dry_days)
        )
    return events


def path(
    p: RiskParams,
    temps: np.ndarray,
    rain: np.ndarray,
    window_start: int,
    base_grades: np.ndarray | Sequence[float],
    rain_block_mm: float,
) -> Path:
    """Run the rules. `temps` (Y, n, 24), `rain` (Y, n); the window is days `window_start..n-1`;
    `base_grades` (3,) or (Y, 3) is the season's grade mix before day effects."""
    if temps.ndim != 3 or rain.shape != temps.shape[:2]:
        raise ValueError("temps must be (Y, n, 24) and rain (Y, n)")
    n = rain.shape[1]
    m = n - window_start
    if m <= 0:
        raise ValueError("empty harvest window")

    dh = degree_hours(temps, p)
    frost_loss = np.minimum(p.frost_max_day, p.k_loss * dh)
    frost_down = np.minimum(p.down_max_day, p.k_down * dh)
    cracked = cracking_events(rain, p)
    daily_keep = (1.0 - frost_loss) * np.where(cracked, 1.0 - p.crack_loss, 1.0)
    keep = np.cumprod(daily_keep, axis=1)[:, window_start:]
    frost_damage = 1.0 - np.cumprod(1.0 - frost_down, axis=1)[:, window_start:]

    # Position in the window: 0 on the first day, 1 on the last.
    x = np.arange(m) / max(1, m - 1)
    weeks_over = np.clip(x - p.overripe_from, 0.0, None) * m / 7.0
    drop = (1.0 - p.drop_per_week) ** weeks_over
    decline = 1.0 - (1.0 - p.decline_per_week) ** weeks_over
    immature = (
        p.immature_c * np.clip(1.0 - x / p.immature_until, 0.0, None) if p.immature_until > 0 else 0 * x
    )

    survival = np.maximum(keep * drop, 1.0 - MAX_TOTAL_LOSS)
    damage = np.minimum(MAX_QUALITY_DAMAGE, 1.0 - (1.0 - frost_damage) * (1.0 - decline))

    base = np.broadcast_to(np.asarray(base_grades, dtype=float), (rain.shape[0], 3))
    pa, pb, pc = (base[:, k : k + 1] for k in range(3))
    qa = pa * (1.0 - damage)
    qb = pb * (1.0 - damage) + pa * damage
    qc = pc + pb * damage
    grades = np.stack([qa * (1.0 - immature), qb * (1.0 - immature), qc + immature * (qa + qb)], axis=-1)

    return Path(
        survival=survival,
        grades=grades,
        harvestable=rain[:, window_start:] < rain_block_mm,
        frost_dh=dh[:, window_start:],
        cracked=cracked[:, window_start:],
    )
