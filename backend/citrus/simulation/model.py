"""Chain-independent simulation model for M4: weather, yield, grade and reference prices.

Every function is pure: randomness comes only from the `Generator` passed in (build it with
`scenario.make_rng(seed, STREAM_..., ...)`), so the same seed gives identical outputs. Floats are
used only for intermediate factors; grams and wei leave this module as ints.
"""

import math
from collections.abc import Iterable, Mapping, Sequence

from numpy.random import Generator

from citrus.simulation.scenario import (
    BPS,
    GRAMS_PER_KG,
    CropSpecV2,
    Grade,
    ScenarioV2,
    TreeSpec,
    marketing_year_of_day,
)

WEATHER_MIN = 0.6
WEATHER_MAX = 1.25
YIELD_NOISE_SIGMA = 0.15  # lognormal sigma of the per-tree, per-season yield noise
ALTERNATE_BEARING_SWING = 0.25  # "on" year x1.25, "off" year x0.75
PEAK_AGE = (8, 25)  # inclusive ages with full yield
PPM = 1_000_000  # fixed-point scale used to turn float factors into integer arithmetic

GRADES: tuple[int, int, int] = (Grade.A.value, Grade.B.value, Grade.C.value)


def _ppm(x: float) -> int:
    return round(x * PPM)


# ---------------------------------------------------------------------------
# Weather and yield
# ---------------------------------------------------------------------------


def season_weather(rng: Generator, crop: CropSpecV2) -> float:
    """Season weather factor for one crop: N(1, crop.weather_sigma) clipped to [0.6, 1.25]."""
    w = float(rng.normal(1.0, crop.weather_sigma))
    return min(WEATHER_MAX, max(WEATHER_MIN, w))


def age_factor(age: int) -> float:
    """Yield relative to a peak-age tree: ramps up to age 8, flat to 25, then declines to 0.6."""
    if age <= 0:
        return 0.0
    lo, hi = PEAK_AGE
    if age < lo:
        return max(0.2, age / lo)
    if age <= hi:
        return 1.0
    return max(0.6, 1.0 - 0.02 * (age - hi))


def bearing_factor(tree: TreeSpec, marketing_year: int) -> float:
    """Alternate bearing: x1.25 in the tree's "on" years, x0.75 in the others; 1 for other crops."""
    if tree.bearing_phase is None:
        return 1.0
    on_year = (marketing_year + tree.bearing_phase) % 2 == 0
    return 1.0 + ALTERNATE_BEARING_SWING if on_year else 1.0 - ALTERNATE_BEARING_SWING


def expected_tree_grams(tree: TreeSpec, marketing_year: int) -> int:
    """Noise-free expectation (weather = 1) for planning, Hal limits and revenue estimates."""
    factor = age_factor(marketing_year - tree.planting_year) * bearing_factor(tree, marketing_year)
    return round(tree.expected_yield_kg * GRAMS_PER_KG * factor)


def tree_yield_grams(rng: Generator, tree: TreeSpec, marketing_year: int, weather: float) -> int:
    """Realized harvest of one tree in one season, in integer grams.

    expected_kg * age factor * weather * lognormal noise (mean 1) * alternate bearing. Draws exactly
    one number from `rng` per call. A bearing tree yields at least 1 g (reports need grams > 0).
    """
    noise = float(rng.lognormal(mean=-(YIELD_NOISE_SIGMA**2) / 2, sigma=YIELD_NOISE_SIGMA))
    age = age_factor(marketing_year - tree.planting_year)
    if age == 0.0:
        return 0
    kg = tree.expected_yield_kg * age * weather * noise * bearing_factor(tree, marketing_year)
    return max(1, round(kg * GRAMS_PER_KG))


# ---------------------------------------------------------------------------
# Grade
# ---------------------------------------------------------------------------


def grade_probabilities(weather: float) -> tuple[float, float, float]:
    """P(A), P(B), P(C). Normal weather gives 0.6 / 0.3 / 0.1; better weather shifts toward A."""
    delta = weather - 1.0
    p_a = min(0.85, max(0.2, 0.6 + 1.5 * delta))
    p_c = min(0.4, max(0.03, 0.1 - 0.5 * delta))
    return p_a, 1.0 - p_a - p_c, p_c


def grade_for(rng: Generator, weather: float) -> int:
    """Quality class of one tree's harvest: 1 = A, 2 = B, 3 = C. Draws one number from `rng`."""
    return grade_from_probs(rng, grade_probabilities(weather))


def grade_from_probs(rng: Generator, probs: Sequence[float]) -> int:
    """A grade drawn from (P(A), P(B), P(C)) with one number from `rng` (M6.2: day-dependent mix)."""
    p_a, p_b = probs[0], probs[1]
    u = float(rng.random())
    if u < p_a:
        return Grade.A.value
    if u < p_a + p_b:
        return Grade.B.value
    return Grade.C.value


# ---------------------------------------------------------------------------
# Reference prices
# ---------------------------------------------------------------------------


def seasonal_factor(scenario: ScenarioV2, crop: CropSpecV2, day: int) -> float:
    """1 + amplitude * cos(2*pi x), x = position in the crop's harvest window (clamped to [0, 1]).

    Prices are highest at the window's edges (little supply) and lowest mid-window (peak supply).
    """
    _, offset = marketing_year_of_day(scenario, day)
    start, end = crop.harvest_window
    x = 0.0 if end == start else min(1.0, max(0.0, (offset - start) / (end - start)))
    return 1.0 + crop.reference_price.seasonal_amplitude * math.cos(2 * math.pi * x)


def _price_per_gram(scenario: ScenarioV2, crop: CropSpecV2, grade: int, factor: float) -> int:
    """base wei/g * factor * scenario multiplier * grade factor, in integer math, rounded down, >= 1."""
    factor_ppm = _ppm(factor * scenario.price_multiplier)
    grade_bps = scenario.hal.grade_factors_bps[grade]
    price = crop.reference_price.base_wei_per_gram * factor_ppm * grade_bps // (PPM * BPS)
    return max(1, price)


def reference_price_series(
    rng: Generator, crop: CropSpecV2, scenario: ScenarioV2, days: Iterable[int]
) -> dict[tuple[int, int], int]:
    """Reference price per (day, grade) in SIM-wei per gram.

    base * seasonal curve * exp(z_t) * price-scenario multiplier * grade factor, where z_t is a
    mean-reverting random walk (AR(1) on log price) stepped once per calendar day from the first to
    the last requested day; the draws depend only on that span, not on which days are requested.
    """
    wanted = sorted(set(days))
    if not wanted:
        return {}
    spec = crop.reference_price
    phi, sigma = spec.mean_reversion, spec.daily_volatility
    stationary_sd = sigma / math.sqrt(1 - phi**2)
    z = float(rng.normal(0.0, stationary_sd))
    wanted_set = set(wanted)
    out: dict[tuple[int, int], int] = {}
    for day in range(wanted[0], wanted[-1] + 1):
        if day > wanted[0]:
            z = phi * z + sigma * float(rng.normal())
        if day in wanted_set:
            factor = seasonal_factor(scenario, crop, day) * math.exp(z)
            for grade in GRADES:
                out[(day, grade)] = _price_per_gram(scenario, crop, grade, factor)
    return out


def expected_price_per_gram(scenario: ScenarioV2, crop: CropSpecV2, day: int, grade: int) -> int:
    """Forecast without the random walk: base * seasonal * scenario multiplier * grade factor."""
    return _price_per_gram(scenario, crop, grade, seasonal_factor(scenario, crop, day))


# ---------------------------------------------------------------------------
# Harvest-day choice (design doc §11.3)
# ---------------------------------------------------------------------------


def expected_revenue(
    day: int,
    expected_grams: int,
    scenario: ScenarioV2,
    crop: CropSpecV2,
    grade_probs: Sequence[float] | None = None,
    cost_wei: int = 0,
    survival_ppm: int | None = None,
) -> int:
    """E[R(t)] = E[Y(t)] * E[P(t)] - C(t) in SIM-wei, rounded down.

    Without harvest risk Y does not depend on the day and the choice is driven by the forecast price
    curve. With it (M6.2), `survival_ppm` is the expected share of the fruit left on day t and
    `grade_probs` that day's expected grade mix. `grade_probs` defaults to `grade_probabilities(1.0)`.
    """
    probs = grade_probs if grade_probs is not None else grade_probabilities(1.0)
    weighted = sum(
        expected_price_per_gram(scenario, crop, day, grade) * _ppm(p)
        for grade, p in zip(GRADES, probs, strict=True)
    )
    grams = expected_grams if survival_ppm is None else expected_grams * survival_ppm // PPM
    return grams * weighted // PPM - cost_wei


DayRisk = tuple[int, Sequence[float]]  # (expected survival in ppm, expected grade mix)


def best_harvest_day(
    candidate_days: Iterable[int],
    expected_grams: int,
    scenario: ScenarioV2,
    crop: CropSpecV2,
    risk: Mapping[int, DayRisk] | None = None,
) -> int:
    """argmax over `candidate_days` of `expected_revenue`; ties go to the earliest day."""
    days = sorted(set(candidate_days))
    if not days:
        raise ValueError("no candidate days")

    def revenue(d: int) -> int:
        if risk is None:
            return expected_revenue(d, expected_grams, scenario, crop)
        survival, probs = risk[d]
        return expected_revenue(d, expected_grams, scenario, crop, probs, survival_ppm=survival)

    return max(days, key=lambda d: (revenue(d), -d))


# ---------------------------------------------------------------------------
# Hal helpers (mirror HalBuyer.sol)
# ---------------------------------------------------------------------------


def hal_daily_limit_grams(
    scenario: ScenarioV2, crop: CropSpecV2, trees: Iterable[TreeSpec], marketing_year: int
) -> int:
    """L ~ multiplier * average daily harvest of the crop over its window (same L for every grade)."""
    total = sum(expected_tree_grams(t, marketing_year) for t in trees if t.crop_id == crop.id)
    mult_ppm = _ppm(scenario.hal.daily_limit_multiplier)
    return max(1, -(-total * mult_ppm // (crop.window_days * PPM)))  # ceil division


def hal_quote(ref_price_per_gram: int, bought: int, grams: int, limit: int, slope_bps: int) -> int:
    """Total HalBuyer pays for `grams` after `bought` grams today: area under p(x), rounded down.

    Same integer formula as `HalBuyer._priceFor`; raises ValueError where the contract reverts.
    """
    if grams <= 0:
        raise ValueError("grams must be positive")
    if bought + grams > limit:
        raise ValueError(f"daily limit exceeded: {grams} requested, {limit - bought} remaining")
    gross = ref_price_per_gram * grams
    num = ref_price_per_gram * slope_bps * grams * (2 * bought + grams)
    den = 2 * limit * BPS
    discount = -(-num // den)  # rounds up, so the total rounds down
    return gross - discount
