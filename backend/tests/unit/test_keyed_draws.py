"""Behaviour decisions with their own draws (`behavior.draws: keyed`, M4 review)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from citrus.simulation.runner import keyed_draw
from citrus.simulation.scenario import (
    DRAW_NO_CLAIM,
    DRAW_NO_PLAN,
    DRAW_REPORT_REJECTED,
    DRAW_TREE_BUY,
    ScenarioV2,
    load_scenario_v2,
    scenario_hash,
)

SMALL = Path(__file__).resolve().parents[1] / "fixtures" / "scenario-small.yaml"


def test_a_decision_draws_the_same_number_whatever_was_drawn_before() -> None:
    keys = [(DRAW_NO_PLAN, 1, 2024, t) for t in range(1, 30)]
    forward = {k: keyed_draw(42, *k) for k in keys}
    backward = {k: keyed_draw(42, *k) for k in reversed(keys)}
    assert forward == backward
    # Drawing other decisions in between changes nothing either.
    for k in keys:
        keyed_draw(42, DRAW_REPORT_REJECTED, *k[1:])
        assert keyed_draw(42, *k) == forward[k]


def test_draws_differ_by_decision_key_and_seed() -> None:
    base = keyed_draw(42, DRAW_REPORT_REJECTED, 1, 2024, 7)
    assert keyed_draw(42, DRAW_NO_PLAN, 1, 2024, 7) != base  # other decision, same tree
    assert keyed_draw(42, DRAW_REPORT_REJECTED, 1, 2024, 8) != base  # other tree
    assert keyed_draw(42, DRAW_REPORT_REJECTED, 1, 2025, 7) != base  # other season
    assert keyed_draw(7, DRAW_REPORT_REJECTED, 1, 2024, 7) != base  # other seed


def test_keyed_draws_are_uniform_enough() -> None:
    draws = [keyed_draw(42, DRAW_TREE_BUY, t) for t in range(2000)]
    assert all(0 <= d < 1 for d in draws)
    assert abs(sum(d < 0.1 for d in draws) / len(draws) - 0.1) < 0.03
    claims = [keyed_draw(42, DRAW_NO_CLAIM, 7, 1, 1, 100, w, 1) for w in range(500)]
    assert len(set(claims)) == len(claims)


def test_draws_is_hashed_only_when_set() -> None:
    sc = load_scenario_v2(SMALL)
    assert sc.behavior.draws is None
    shared = sc.model_copy(update={"behavior": sc.behavior.model_copy(update={"draws": None})})
    assert scenario_hash(shared) == scenario_hash(sc)
    keyed = sc.model_copy(update={"behavior": sc.behavior.model_copy(update={"draws": "keyed"})})
    assert scenario_hash(keyed) != scenario_hash(sc)


def test_draws_accepts_only_known_modes() -> None:
    data = load_scenario_v2(SMALL).model_dump()
    data["behavior"]["draws"] = "keyed"
    assert ScenarioV2.model_validate(data).behavior.draws == "keyed"
    data["behavior"]["draws"] = "random"
    with pytest.raises(ValidationError):
        ScenarioV2.model_validate(data)
