from collections import Counter
from pathlib import Path
from statistics import mean

import pytest

from citrus.simulation.model import (
    age_factor,
    best_harvest_day,
    expected_price_per_gram,
    expected_revenue,
    expected_tree_grams,
    grade_for,
    grade_from_probs,
    grade_probabilities,
    hal_daily_limit_grams,
    hal_quote,
    reference_price_series,
    season_weather,
    tree_yield_grams,
)
from citrus.simulation.scenario import (
    STREAM_GRADE,
    STREAM_PRICE,
    STREAM_WEATHER,
    STREAM_YIELD,
    ScenarioV2,
    TreeSpec,
    expand_trees,
    load_scenario_v2,
    make_rng,
    season_schedule,
)

SCENARIO = Path(__file__).resolve().parents[3] / "scenarios" / "kumluca-100.yaml"
WASHINGTON = 1
MANDARIN = 5


@pytest.fixture(scope="module")
def scenario() -> ScenarioV2:
    return load_scenario_v2(SCENARIO)


@pytest.fixture(scope="module")
def trees(scenario: ScenarioV2) -> list[TreeSpec]:
    return expand_trees(scenario)


def simulate_season(scenario: ScenarioV2, trees: list[TreeSpec], crop_id: int, year: int) -> list[tuple]:
    crop = scenario.crop(crop_id)
    weather = season_weather(make_rng(scenario.seed, STREAM_WEATHER, crop_id, year), crop)
    y_rng = make_rng(scenario.seed, STREAM_YIELD, crop_id, year)
    g_rng = make_rng(scenario.seed, STREAM_GRADE, crop_id, year)
    return [
        (t.tree_id, tree_yield_grams(y_rng, t, year, weather), grade_for(g_rng, weather))
        for t in trees
        if t.crop_id == crop_id
    ]


def washington_prices(scenario: ScenarioV2, seed: int) -> dict[tuple[int, int], int]:
    sch = season_schedule(scenario, scenario.seasons[0])
    days = range(sch.window_start_day, sch.window_end_day + 1)
    return reference_price_series(
        make_rng(seed, STREAM_PRICE, WASHINGTON, 2026), scenario.crop(WASHINGTON), scenario, days
    )


# --- determinism -----------------------------------------------------------


def test_same_seed_same_outputs(scenario: ScenarioV2, trees: list[TreeSpec]) -> None:
    for crop in scenario.crops:
        assert simulate_season(scenario, trees, crop.id, 2026) == simulate_season(
            scenario, trees, crop.id, 2026
        )
    assert washington_prices(scenario, 42) == washington_prices(scenario, 42)


def test_different_seed_different_outputs(scenario: ScenarioV2, trees: list[TreeSpec]) -> None:
    other = scenario.model_copy(update={"seed": 1})
    assert simulate_season(scenario, trees, WASHINGTON, 2026) != simulate_season(
        other, trees, WASHINGTON, 2026
    )
    assert washington_prices(scenario, 42) != washington_prices(scenario, 1)


def test_price_series_does_not_depend_on_requested_subset(scenario: ScenarioV2) -> None:
    crop = scenario.crop(WASHINGTON)
    full = washington_prices(scenario, 42)
    sparse = reference_price_series(
        make_rng(42, STREAM_PRICE, WASHINGTON, 2026), crop, scenario, [61, 100, 152]
    )
    assert all(sparse[k] == full[k] for k in sparse)
    assert reference_price_series(make_rng(42), crop, scenario, []) == {}


# --- integer outputs ---------------------------------------------------------


def test_outputs_are_ints(scenario: ScenarioV2, trees: list[TreeSpec]) -> None:
    for crop in scenario.crops:
        for _, grams, grade in simulate_season(scenario, trees, crop.id, 2026):
            assert type(grams) is int and grams > 0
            assert type(grade) is int and grade in (1, 2, 3)
    prices = washington_prices(scenario, 42)
    assert len(prices) == 181 * 3  # Washington window: 1 Nov - 30 Apr
    assert all(type(k[0]) is int and type(v) is int and v > 0 for k, v in prices.items())
    crop = scenario.crop(WASHINGTON)
    assert type(expected_revenue(61, 80_000, scenario, crop)) is int
    assert type(expected_tree_grams(trees[0], 2026)) is int


# --- distributions -----------------------------------------------------------


def test_weather_is_clipped_and_centered(scenario: ScenarioV2) -> None:
    crop = scenario.crop(WASHINGTON)
    rng = make_rng(1)
    ws = [season_weather(rng, crop) for _ in range(5000)]
    assert min(ws) >= 0.6 and max(ws) <= 1.25
    assert abs(mean(ws) - 1.0) < 0.01


def test_mean_yield_close_to_expected() -> None:
    rng = make_rng(2)
    tree = TreeSpec(1, 1, WASHINGTON, planting_year=2010, expected_yield_kg=80, bearing_phase=None)
    grams = [tree_yield_grams(rng, tree, 2026, weather=1.0) for _ in range(5000)]
    assert abs(mean(grams) / 80_000 - 1) < 0.15
    assert abs(mean(grams) / 80_000 - 1) < 0.02  # noise has mean 1


def test_orchard_mean_yield_within_15_percent(scenario: ScenarioV2, trees: list[TreeSpec]) -> None:
    rng = make_rng(3)
    for crop in scenario.crops:
        own = [t for t in trees if t.crop_id == crop.id]
        grams = [tree_yield_grams(rng, t, 2026, 1.0) for t in own for _ in range(50)]
        expected = mean(expected_tree_grams(t, 2026) for t in own)
        assert abs(mean(grams) / expected - 1) < 0.15, crop.code


def test_young_and_old_trees_yield_less() -> None:
    assert age_factor(0) == 0.0
    assert age_factor(2) < age_factor(5) < age_factor(8) == age_factor(25) == 1.0
    assert 0.6 <= age_factor(40) < age_factor(26) < 1.0
    young = TreeSpec(1, 1, WASHINGTON, planting_year=2026, expected_yield_kg=80, bearing_phase=None)
    assert tree_yield_grams(make_rng(0), young, 2026, 1.0) == 0


def test_grade_a_most_common_in_normal_weather() -> None:
    rng = make_rng(4)
    counts = Counter(grade_for(rng, 1.0) for _ in range(5000))
    assert counts[1] > counts[2] > counts[3]
    for w in (0.6, 0.9, 1.0, 1.25):
        assert sum(grade_probabilities(w)) == pytest.approx(1.0)
    assert grade_probabilities(1.2)[0] > grade_probabilities(1.0)[0] > grade_probabilities(0.7)[0]


def test_grade_from_probs_matches_grade_for() -> None:
    for w in (0.7, 1.0, 1.2):
        a = [grade_for(make_rng(9, i), w) for i in range(200)]
        b = [grade_from_probs(make_rng(9, i), grade_probabilities(w)) for i in range(200)]
        assert a == b
    assert grade_from_probs(make_rng(1), (0.0, 0.0, 1.0)) == 3


def test_alternate_bearing_flips_between_years(trees: list[TreeSpec]) -> None:
    mandarins = [t for t in trees if t.crop_id == MANDARIN]
    for t in mandarins:
        a, b, c = (expected_tree_grams(t, y) for y in (2026, 2027, 2028))
        assert (a > b) == (c > b)
        assert max(a, b) / min(a, b) > 1.3  # x1.25 vs x0.75, damped by the young-tree ramp
    others = [t for t in trees if t.crop_id == WASHINGTON and 8 <= 2026 - t.planting_year <= 24]
    for t in others:
        assert expected_tree_grams(t, 2026) == expected_tree_grams(t, 2027)


def test_prices_follow_grades_and_scenario(scenario: ScenarioV2) -> None:
    prices = washington_prices(scenario, 42)
    for day in range(61, 242):
        assert prices[(day, 1)] > prices[(day, 2)] > prices[(day, 3)]
    crop = scenario.crop(WASHINGTON)
    # base 25 SIM/kg = 25e15 wei/g; mid-window the seasonal curve is at 1 - amplitude
    mid = expected_price_per_gram(scenario, crop, (61 + 241) // 2, 1)
    assert mid == pytest.approx(25 * 10**15 * 0.85, rel=1e-3)
    scarce = scenario.model_copy(update={"price_scenario": "kitlik"})
    assert expected_price_per_gram(scarce, crop, 100, 1) > expected_price_per_gram(scenario, crop, 100, 1)
    # random walk stays reasonably near the forecast
    for day in range(61, 242):
        ratio = prices[(day, 1)] / expected_price_per_gram(scenario, crop, day, 1)
        assert 0.7 < ratio < 1.4


# --- harvest choice and Hal helpers ---------------------------------------------


def test_best_harvest_day_maximizes_expected_revenue(scenario: ScenarioV2) -> None:
    crop = scenario.crop(WASHINGTON)
    days = range(61, 242)
    best = best_harvest_day(days, 80_000, scenario, crop)
    assert best in (61, 241)  # window edges carry the seasonal premium
    revenue = expected_revenue(best, 80_000, scenario, crop)
    assert all(expected_revenue(d, 80_000, scenario, crop) <= revenue for d in days)
    assert best_harvest_day(range(100, 110), 80_000, scenario, crop) == 100  # farthest from mid-window
    assert expected_revenue(best, 80_000, scenario, crop, cost_wei=10**18) == revenue - 10**18
    with pytest.raises(ValueError):
        best_harvest_day([], 1, scenario, crop)


def test_harvest_risk_moves_the_best_day(scenario: ScenarioV2) -> None:
    crop = scenario.crop(WASHINGTON)
    days = range(61, 242)
    normal = grade_probabilities(1.0)
    # Late days lose half the fruit: the early window edge wins.
    risk = {d: (1_000_000 if d < 150 else 500_000, normal) for d in days}
    assert best_harvest_day(days, 80_000, scenario, crop, risk) == 61
    assert expected_revenue(61, 80_000, scenario, crop, normal, survival_ppm=500_000) == pytest.approx(
        expected_revenue(61, 80_000, scenario, crop) / 2, rel=1e-6
    )
    # A frost-free late edge with all-A fruit beats an early edge with all-C fruit.
    graded = {d: (1_000_000, (0.0, 0.0, 1.0) if d < 150 else (1.0, 0.0, 0.0)) for d in days}
    assert best_harvest_day(days, 80_000, scenario, crop, graded) == 241


def test_hal_daily_limit(scenario: ScenarioV2, trees: list[TreeSpec]) -> None:
    crop = scenario.crop(WASHINGTON)
    limit = hal_daily_limit_grams(scenario, crop, trees, 2026)
    total = sum(expected_tree_grams(t, 2026) for t in trees if t.crop_id == WASHINGTON)
    assert limit == pytest.approx(1.5 * total / 181, abs=1)


def test_hal_quote_matches_contract_rules() -> None:
    ref, limit, slope = 25 * 10**15, 100_000, 4000
    whole = hal_quote(ref, 0, limit, limit, slope)
    assert whole == ref * limit * 8 // 10  # average price over a full quota: 1 - 0.4/2
    parts = hal_quote(ref, 0, 40_000, limit, slope) + hal_quote(ref, 40_000, 60_000, limit, slope)
    assert parts <= whole  # splitting never pays more
    assert hal_quote(ref, 0, 1, limit, 0) == ref
    with pytest.raises(ValueError):
        hal_quote(ref, 90_000, 20_000, limit, slope)
    with pytest.raises(ValueError):
        hal_quote(ref, 0, 0, limit, slope)
