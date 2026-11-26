from collections import Counter
from pathlib import Path

import pytest
import yaml
from eth_account import Account
from pydantic import ValidationError

from citrus.simulation.scenario import (
    HarvestPolicySpec,
    ScenarioV2,
    expand_trees,
    load_scenario_v2,
    marketing_year_of_day,
    marketing_year_start_day,
    scenario_hash,
    season_schedule,
)

SCENARIO = Path(__file__).resolve().parents[3] / "scenarios" / "kumluca-100.yaml"
ANVIL_MNEMONIC = "test test test test test test test test test test test junk"


@pytest.fixture(scope="module")
def scenario() -> ScenarioV2:
    return load_scenario_v2(SCENARIO)


def raw() -> dict:
    return yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))


SMALL = Path(__file__).resolve().parents[1] / "fixtures" / "scenario-small.yaml"
# Pinned before M6.2: a scenario without `harvest_risk` keeps its hash.
PINNED_SMALL_HASH = "f46e0e78d517bea36abd135b3c9656963c385baf67319c11e462ad9a60e26906"


def test_scenarios_without_new_keys_keep_their_hash() -> None:
    assert scenario_hash(load_scenario_v2(SMALL)) == PINNED_SMALL_HASH


def test_loads_basic_fields(scenario: ScenarioV2) -> None:
    assert scenario.seed == 42
    assert scenario.start_date.isoformat() == "2026-09-01"
    assert [c.id for c in scenario.crops] == [1, 2, 3, 4, 5, 6]
    assert scenario.orchard.location_id == 7
    assert scenario.orchard.producer == scenario.actor("producer").address
    assert scenario.price_multiplier == 1.0
    assert scenario.hal.slope_bps == 4000
    assert scenario.hal.grade_factors_bps == {1: 10000, 2: 8000, 3: 5500}
    assert [c.code for c in scenario.crops if c.alternate_bearing] == ["MANDARIN"]


def test_expands_to_100_trees(scenario: ScenarioV2) -> None:
    trees = expand_trees(scenario)
    assert [t.tree_id for t in trees] == list(range(1, 101))
    assert Counter(t.crop_id for t in trees) == {1: 40, 2: 20, 3: 10, 4: 10, 5: 10, 6: 10}
    for t in trees:
        crop = scenario.crop(t.crop_id)
        lo, hi = crop.planting_year_range
        assert lo <= t.planting_year <= hi
        assert isinstance(t.expected_yield_kg, int)
        assert 0.85 * crop.expected_yield_kg <= t.expected_yield_kg <= 1.15 * crop.expected_yield_kg
        assert (t.bearing_phase is not None) == crop.alternate_bearing
    phases = {t.bearing_phase for t in trees if t.bearing_phase is not None}
    assert phases == {0, 1}


def test_expansion_is_deterministic(scenario: ScenarioV2) -> None:
    assert expand_trees(scenario) == expand_trees(load_scenario_v2(SCENARIO))
    other = scenario.model_copy(update={"seed": 7})
    assert expand_trees(other) != expand_trees(scenario)


def test_actor_addresses_match_anvil_mnemonic(scenario: ScenarioV2) -> None:
    Account.enable_unaudited_hdwallet_features()
    for a in scenario.actors:
        derived = Account.from_mnemonic(ANVIL_MNEMONIC, account_path=f"m/44'/60'/0'/0/{a.index}").address
        assert a.address == derived.lower(), a.key


def test_investors_and_genesis(scenario: ScenarioV2) -> None:
    # A scenario chain starts empty (DeployLocal SEED=false), so every investor is funded here.
    funded = [a for a in scenario.investors if a.sim_genesis_sim > 0]
    assert [a.index for a in funded] == [4, 5, *range(7, 17)]
    assert all(5_000 <= a.sim_genesis_sim <= 20_000 for a in funded)
    assert scenario.actor("buyer").sim_genesis_sim > 0
    assert funded[0].sim_genesis_wei == funded[0].sim_genesis_sim * 10**18


def test_season_schedules(scenario: ScenarioV2) -> None:
    by_key = {(s.crop, s.marketing_year): season_schedule(scenario, s) for s in scenario.seasons}
    assert len(by_key) == 7
    washington = by_key[(1, 2026)]
    assert (washington.window_start_day, washington.window_end_day) == (61, 241)  # 1 Nov - 30 Apr
    assert by_key[(2, 2026)].window_start_day == 181  # 1 Mar 2027
    next_year = by_key[(1, 2027)]
    assert next_year.window_start_day == 365 + 61
    for s in by_key.values():
        assert 0 < s.plan_deadline_day < s.window_start_day <= s.window_end_day
        assert s.beneficiary_share_bps == 7000


def test_marketing_year_days(scenario: ScenarioV2) -> None:
    assert marketing_year_start_day(scenario, 2026) == 0
    assert marketing_year_start_day(scenario, 2027) == 365
    assert marketing_year_of_day(scenario, 0) == (2026, 0)
    assert marketing_year_of_day(scenario, 364) == (2026, 364)
    assert marketing_year_of_day(scenario, 365) == (2027, 0)


def test_hash_is_stable_and_sensitive(scenario: ScenarioV2) -> None:
    h = scenario_hash(scenario)
    assert len(h) == 64
    assert h == scenario_hash(load_scenario_v2(SCENARIO))
    assert h != scenario_hash(scenario.model_copy(update={"seed": 43}))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("price_scenario",), "felaket"),
        (("hal", "grade_factors_bps"), {1: 10000, 2: 8000}),
        (("crops", 0, "daily_capacity"), 0),
        (("crops", 5, "plan_deadline_offset"), 30),  # pomegranate deadline before day 1
        (("behavior", "sell_to_hal_share"), 0.9),  # + list share > 1
    ],
)
def test_rejects_invalid(path: tuple, value: object) -> None:
    data = raw()
    node = data
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(ValidationError):
        ScenarioV2.model_validate(data)


def test_harvest_risk_needs_dated_weather_and_known_profiles() -> None:
    data = raw()
    assert ScenarioV2.model_validate(data).harvest_risk is not None
    for change, match in (
        ({"weather": {"mode": "replay", "years": [2024]}}, "weather.mode=dates"),
        ({"harvest_risk": {"crops": {"MANDARIN": "banana"}}}, "unknown profile"),
        ({"harvest_risk": {"crops": {"KIWI": "satsuma"}}}, "unknown crop"),
        (
            {"harvest_risk": {"crops": {"MANDARIN": "satsuma"}, "overrides": {"MANDARIN": {"x": 1}}}},
            "unknown",
        ),
        ({"prices": {"mode": "model"}, "harvest_risk": None}, "needs real prices"),
    ):
        with pytest.raises(ValidationError, match=match):
            ScenarioV2.model_validate({**data, **change})


def test_harvest_risk_is_part_of_the_hash(scenario: ScenarioV2) -> None:
    assert scenario.harvest_risk is not None
    off = scenario.model_copy(update={"harvest_risk": None})
    assert scenario_hash(off) != scenario_hash(scenario)
    params = scenario.harvest_risk.params("MANDARIN")
    assert params is not None and params.t_crit == -2.2


def test_harvest_policy_and_yearly_budget_are_hashed_only_when_set(scenario: ScenarioV2) -> None:
    base = scenario.model_copy(update={"harvest_policy": None})
    base = base.model_copy(
        update={"hal": base.hal.model_copy(update={"budget_per_marketing_year_sim": None})}
    )
    assert base.policy.kind == "naive"
    with_policy = base.model_copy(update={"harvest_policy": HarvestPolicySpec(kind="optimizer")})
    with_budget = base.model_copy(
        update={"hal": base.hal.model_copy(update={"budget_per_marketing_year_sim": 250_000})}
    )
    hashes = {scenario_hash(base), scenario_hash(with_policy), scenario_hash(with_budget)}
    assert len(hashes) == 3
    assert with_budget.hal.yearly_budget_wei == 250_000 * 10**18


def test_optimizer_needs_harvest_risk() -> None:
    data = raw()
    ok = ScenarioV2.model_validate({**data, "harvest_policy": {"kind": "optimizer", "lam": 1.0}})
    assert ok.policy.lam == 1.0
    with pytest.raises(ValidationError, match="needs harvest_risk"):
        ScenarioV2.model_validate({**data, "harvest_risk": None, "harvest_policy": {"kind": "optimizer"}})
    with pytest.raises(ValidationError):
        ScenarioV2.model_validate({**data, "harvest_policy": {"kind": "optimizer", "alpha": 1.0}})


def test_valuation_is_hashed_only_when_set_and_needs_harvest_risk(scenario: ScenarioV2) -> None:
    assert scenario.valuation is not None and scenario.valuation.discount_rate == 0.08
    assert scenario.valuation.max_age == 40
    without = scenario.model_copy(update={"valuation": None})
    data = without.model_dump(mode="json")
    data.pop("valuation")
    assert scenario_hash(without) == scenario_hash(ScenarioV2.model_validate(data))
    assert scenario_hash(without) != scenario_hash(scenario)
    with pytest.raises(ValidationError, match="valuation needs harvest_risk"):
        ScenarioV2.model_validate({**raw(), "harvest_risk": None})
    with pytest.raises(ValidationError):
        ScenarioV2.model_validate({**raw(), "valuation": {"discount_rate": 0}})


def test_rejects_unknown_season_crop() -> None:
    data = raw()
    data["seasons"].append({"crop": 9, "marketing_year": 2026})
    with pytest.raises(ValidationError):
        ScenarioV2.model_validate(data)


def _without_actors(
    data: dict, *, kinds: frozenset[str] = frozenset(), keys: frozenset[str] = frozenset()
) -> dict:
    data["actors"] = [a for a in data["actors"] if a["kind"] not in kinds and a["key"] not in keys]
    return data


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: _without_actors(d, kinds=frozenset({"investor"})), "has 0"),
        (lambda d: _without_actors(d, keys=frozenset({"buyer"})), "needs 'buyer'"),
        (lambda d: _without_actors(d, keys=frozenset({"auditor"})), "needs 'auditor'"),
        (lambda d: {**d, "orchard": {**d["orchard"], "producer": "0x" + "11" * 20}}, "orchard.producer"),
        (lambda d: {**d, "orchard": {**d["orchard"], "producer": "0x1234"}}, "String should match"),
        (lambda d: {**d, "orchard": {**d["orchard"], "location_id": 2**32}}, "uint32"),
    ],
)
def test_rejects_scenarios_the_runner_cannot_play(change, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ScenarioV2.model_validate(change(raw()))


def test_a_crop_with_two_seasons_needs_two_investors() -> None:
    data = raw()
    investors = [a for a in data["actors"] if a["kind"] == "investor"]
    data["actors"] = [a for a in data["actors"] if a["kind"] != "investor"] + investors[:1]
    with pytest.raises(ValidationError, match="at least 2 investor"):
        ScenarioV2.model_validate(data)
    data["seasons"] = [s for s in data["seasons"] if s["marketing_year"] == 2026]
    ScenarioV2.model_validate(data)


def test_rejects_values_outside_the_contract_ranges() -> None:
    data = raw()
    data["crops"][0]["shelf_life_days"] = 2**32 - 10  # lot expiry overflows uint32
    with pytest.raises(ValidationError, match="last lot expiry day"):
        ScenarioV2.model_validate(data)
    data = raw()
    data["crops"][0]["daily_capacity"] = 2**16
    with pytest.raises(ValidationError, match="daily_capacity"):
        ScenarioV2.model_validate(data)


def test_market_series_description_shows_each_product_with_its_varieties() -> None:
    from citrus.data.specs import MarketSeriesSpec

    def describe(products: tuple[str, ...], varieties: tuple[str, ...] = ()) -> str:
        return MarketSeriesSpec(products=products, varieties=varieties).describe()

    prefix = "hal.gov.tr ulusal ortalaması: "
    assert describe(("PORTAKAL",)) == prefix + "PORTAKAL (tüm çeşitler)"
    assert describe(("PORTAKAL",), ("VALENCİA",)) == prefix + "PORTAKAL (VALENCİA çeşidi)"
    # a single-variety product (its variety is its own name) is shown bare
    washington = describe(("PORTAKAL", "PORTAKAL WASHİNGTON"), ("FİNİKE", "PORTAKAL WASHİNGTON"))
    assert washington == prefix + "PORTAKAL (FİNİKE çeşidi), PORTAKAL WASHİNGTON"


# ---------------------------------------------------------------- producer agreements (M11)


@pytest.mark.parametrize(
    ("kind", "bps", "fee", "ok"),
    [
        ("harvest_share", 0, None, True),
        ("harvest_share", 10_000, 0, True),
        ("harvest_share", 7_000, 1, False),
        ("fixed_fee", 10_000, 1, True),
        ("fixed_fee", 10_000, None, False),
        ("fixed_fee", 9_999, 450, False),
        ("hybrid", 1, 225, True),
        ("hybrid", 9_999, 225, True),
        ("hybrid", 0, 225, False),
        ("hybrid", 10_000, 225, False),
        ("hybrid", 8_500, 0, False),
        ("hybrid", 8_500, (2**128 - 1) // 10**18 + 1, False),  # over CitrusSeasonManager.MAX_FEE_WEI
    ],
)
def test_agreement_follows_the_contract_rule(kind: str, bps: int, fee: int | None, ok: bool) -> None:
    """The same table as CitrusSeasonManager._validateAgreement (ProducerAgreements.t.sol)."""
    data = {**raw(), "default_agreement": {"kind": kind, "beneficiary_share_bps": bps, "fixed_fee_sim": fee}}
    if ok:
        ScenarioV2.model_validate(data)
    else:
        with pytest.raises(ValidationError):
            ScenarioV2.model_validate(data)


def test_agreement_fee_is_hashed_only_when_set(scenario: ScenarioV2) -> None:
    data = raw()
    data["default_agreement"] = {**data["default_agreement"], "fixed_fee_sim": None}
    assert scenario_hash(ScenarioV2.model_validate(data)) == scenario_hash(scenario)
    data["default_agreement"] = {"kind": "hybrid", "beneficiary_share_bps": 8_500, "fixed_fee_sim": 225}
    hybrid = ScenarioV2.model_validate(data)
    assert scenario_hash(hybrid) != scenario_hash(scenario)
    schedule = season_schedule(hybrid, hybrid.seasons[0])
    assert (schedule.agreement_kind, schedule.beneficiary_share_bps, schedule.fee_wei) == (
        3,
        8_500,
        225 * 10**18,
    )
    assert season_schedule(scenario, scenario.seasons[0]).fee_wei == 0


@pytest.mark.parametrize(
    ("name", "kind"), [("kumluca-100-fixed.yaml", "fixed_fee"), ("kumluca-100-hybrid.yaml", "hybrid")]
)
def test_fee_scenarios_extend_kumluca_100(scenario: ScenarioV2, name: str, kind: str) -> None:
    derived = load_scenario_v2(SCENARIO.parent / name)
    assert derived.default_agreement.kind == kind and derived.default_agreement.fee_wei > 0
    assert derived.seasons == scenario.seasons and derived.seed == scenario.seed
    assert scenario_hash(derived) != scenario_hash(scenario)
