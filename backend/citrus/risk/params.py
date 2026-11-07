"""Crop risk profiles: default value and plausible range of every rule parameter (ADR-0005).

The values are literature-informed guesses, not fitted: there is no tree-level loss data. The ranges
are what the sensitivity analysis (`citrus risk sensitivity`) sweeps. Sources are in
docs/research/m6-2-hava-riski.md.
"""

from dataclasses import dataclass, fields, replace
from typing import Any

# Value of a gram by grade relative to A: the scenario's Hal grade factors (A / B / C).
GRADE_VALUE = (1.0, 0.8, 0.55)
MAX_TOTAL_LOSS = 0.95  # what is left on a tree never drops below 5 % (a report needs grams > 0)
MAX_QUALITY_DAMAGE = 0.9


@dataclass(frozen=True, slots=True)
class RiskParams:
    """One crop's rules. Temperatures in degC, rain in mm, rates per degree-hour or per week."""

    # Frost on fruit hanging on the tree: degree-hours below the critical fruit temperature.
    t_crit: float  # fruit freezing threshold
    grid_bias: float  # added to the reanalysis temperature (ERA5 underestimates valley frost)
    k_loss: float  # share of the fruit lost per degree-hour
    k_down: float  # share of the remaining fruit downgraded per degree-hour
    exposure_from: int  # fruit counts as hanging from this day of the marketing year (from 1 Sep)
    # Maturity: early harvest is short of sugar (more C), late harvest drops and declines.
    immature_until: float  # share of the window at whose start fruit is immature
    immature_c: float  # extra C share on the window's first day, fading to 0 at `immature_until`
    overripe_from: float  # share of the window after which fruit over-ripens
    drop_per_week: float  # share of the fruit dropping per week of over-ripeness
    decline_per_week: float  # share of A/B fruit moving one grade down per week of over-ripeness
    # Cracking: heavy rain after a dry spell splits fruit (pomegranate, mandarin).
    crack_loss: float  # share of the hanging fruit lost per cracking event (0 = off)
    crack_rain_mm: float  # rain within 3 days that triggers an event
    crack_dry_days: int  # dry days (< 1 mm) needed before the rain
    frost_max_day: float = 0.6  # cap of the frost loss of a single night
    down_max_day: float = 0.5


PROFILES: dict[str, RiskParams] = {
    # Satsuma: the most frost sensitive citrus fruit here; puffs and drops when left late.
    "satsuma": RiskParams(
        t_crit=-2.2, grid_bias=-1.0, k_loss=0.02, k_down=0.02, exposure_from=30,
        immature_until=0.1, immature_c=0.1, overripe_from=0.6, drop_per_week=0.01,
        decline_per_week=0.02, crack_loss=0.05, crack_rain_mm=30, crack_dry_days=21,
    ),
    # Navel / Valencia oranges: thicker peel, a lower threshold; slow late decline.
    "orange": RiskParams(
        t_crit=-2.8, grid_bias=-1.0, k_loss=0.02, k_down=0.02, exposure_from=30,
        immature_until=0.1, immature_c=0.15, overripe_from=0.75, drop_per_week=0.01,
        decline_per_week=0.01, crack_loss=0.0, crack_rain_mm=30, crack_dry_days=21,
    ),
    "blood_orange": RiskParams(
        t_crit=-2.8, grid_bias=-1.0, k_loss=0.02, k_down=0.02, exposure_from=30,
        immature_until=0.15, immature_c=0.15, overripe_from=0.7, drop_per_week=0.015,
        decline_per_week=0.015, crack_loss=0.0, crack_rain_mm=30, crack_dry_days=21,
    ),
    # Lemon: damaged at the highest temperature; holds well on the tree.
    "lemon": RiskParams(
        t_crit=-1.7, grid_bias=-1.0, k_loss=0.02, k_down=0.02, exposure_from=30,
        immature_until=0.05, immature_c=0.05, overripe_from=0.8, drop_per_week=0.005,
        decline_per_week=0.01, crack_loss=0.0, crack_rain_mm=30, crack_dry_days=21,
    ),
    # Pomegranate: harvested before the frost season; cracks after autumn rain on dry soil.
    "pomegranate": RiskParams(
        t_crit=-3.0, grid_bias=-1.0, k_loss=0.02, k_down=0.02, exposure_from=0,
        immature_until=0.1, immature_c=0.1, overripe_from=0.7, drop_per_week=0.01,
        decline_per_week=0.02, crack_loss=0.15, crack_rain_mm=20, crack_dry_days=21,
    ),
}  # fmt: skip

# Plausible range of each parameter (shared by all profiles unless a profile has its own).
RANGES: dict[str, tuple[float, float]] = {
    "t_crit": (-1.0, 1.0),  # relative: +/- 1 degC around the profile's threshold
    "grid_bias": (-2.0, 0.0),
    "k_loss": (0.005, 0.04),
    "k_down": (0.005, 0.04),
    "immature_c": (0.0, 0.25),
    "overripe_from": (-0.15, 0.15),  # relative to the profile's value
    "drop_per_week": (0.0, 0.03),
    "decline_per_week": (0.0, 0.05),
    "crack_loss": (0.0, 0.3),
    "crack_rain_mm": (15.0, 40.0),
}
RELATIVE = frozenset({"t_crit", "overripe_from"})
INTEGER = frozenset({"exposure_from", "crack_dry_days"})


def profile(name: str, overrides: dict[str, Any] | None = None) -> RiskParams:
    if name not in PROFILES:
        raise ValueError(f"unknown risk profile {name!r}; known: {', '.join(PROFILES)}")
    p = PROFILES[name]
    if overrides:
        known = {f.name for f in fields(RiskParams)}
        unknown = set(overrides) - known
        if unknown:
            raise ValueError(f"unknown risk parameter(s) {sorted(unknown)}")
        p = replace(p, **overrides)
    return p


def bounds(p: RiskParams, name: str) -> tuple[float, float]:
    """Absolute (low, high) of a parameter for profile `p`."""
    lo, hi = RANGES[name]
    if name in RELATIVE:
        base = float(getattr(p, name))
        return base + lo, base + hi
    return lo, hi


def swept(p: RiskParams) -> list[str]:
    """Parameters that change the outcome of this profile (cracking ones only where it cracks)."""
    names = [n for n in RANGES if not n.startswith("crack_")]
    if p.crack_loss > 0:
        names += ["crack_loss", "crack_rain_mm"]
    return names
