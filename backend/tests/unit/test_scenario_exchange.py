"""M7.6.4: the scenario's `exchange:` section and `extends:` (no chain)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from citrus.config import REPO_ROOT
from citrus.simulation.scenario import (
    ExchangeSpec,
    ScenarioV2,
    load_scenario_data,
    load_scenario_v2,
    scenario_hash,
)

SCENARIOS = REPO_ROOT / "scenarios"


def test_the_exchange_scenario_is_kumluca_100_plus_its_section() -> None:
    base = load_scenario_v2(SCENARIOS / "kumluca-100.yaml")
    ex = load_scenario_v2(SCENARIOS / "kumluca-100-exchange.yaml")
    assert base.exchange is None and ex.exchange is not None
    assert ex.model_dump(exclude={"name", "exchange"}) == base.model_dump(exclude={"name", "exchange"})
    # kumluca-100's identity does not move: an unset section is left out of the hash.
    assert scenario_hash(ScenarioV2.model_validate({**base.model_dump(), "exchange": None})) == scenario_hash(
        base
    )
    assert scenario_hash(ex) != scenario_hash(base)
    assert {b["account"] for b in ex.exchange.bots}.isdisjoint({a.index for a in ex.actors} | {18})


def test_extends_replaces_top_level_keys_and_refuses_a_loop(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text("name: a\nseed: 1\nhal: {x: 1}\n")
    (tmp_path / "b.yaml").write_text("extends: a.yaml\nseed: 2\n")
    (tmp_path / "loop.yaml").write_text("extends: loop.yaml\n")
    assert load_scenario_data(tmp_path / "b.yaml") == {"name": "a", "seed": 2, "hal": {"x": 1}}
    with pytest.raises(ValueError, match="extends itself"):
        load_scenario_data(tmp_path / "loop.yaml")


def test_shocks_are_levels_from_their_day_on() -> None:
    spec = ExchangeSpec.model_validate({"shocks": [{"day": 20, "bps": -3_000}, {"day": 35, "bps": 0}]})
    assert [spec.level_bps(d) for d in (19, 20, 34, 35, 90)] == [0, -3_000, -3_000, 0, 0]
    with pytest.raises(ValidationError):
        ExchangeSpec.model_validate({"rounds_per_day": 0})
    with pytest.raises(ValidationError):
        ExchangeSpec.model_validate({"holders": {"exchange_share": 1.5}})


def test_the_dev_scenario_marks_its_bots() -> None:
    """M8.6: the dev stack's bot accounts (`scenarios/bots/dev.yaml`) carry a kind in the seed."""
    from citrus.scenario.seed import load_scenario

    spec = load_scenario(SCENARIOS / "kumluca-2026.yaml")
    kinds = {a.index: a.kind for a in spec.actors}
    assert kinds[19] == "market_maker"
    assert all(kinds[i] == "bot" for i in range(20, 28))
    assert all(kinds[i] is None for i in kinds if i < 19)
