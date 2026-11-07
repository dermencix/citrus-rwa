"""The rolling-origin evaluation on synthetic data: as-of model choice, no leakage end to end,
determinism and validation-only model selection. CatBoost runs with few iterations."""

from datetime import date, timedelta

import pytest

from citrus.ml import evaluate
from citrus.ml.evaluate import (
    ALL_CROPS,
    SELECTION_PERIOD,
    Evaluation,
    cutoff_for,
    cutoffs,
    select_family,
)
from citrus.ml.features import complete_by
from citrus.ml.store import forecast_hash
from tests.ml import synthetic

FAST = {
    "depth": 3,
    "iterations": 20,
    "learning_rate": 0.2,
    "one_hot_max_size": 8,
    "boosting_type": "Plain",
    "thread_count": 2,
}


@pytest.fixture(scope="module")
def full() -> Evaluation:
    cs = synthetic.crops()
    return evaluate.run(cs, synthetic.context(cs), data_hash="0xtest", seed=0, catboost_params=FAST)


def test_every_forecast_uses_the_latest_cutoff_known_at_its_origin(full: Evaluation) -> None:
    cuts = cutoffs(synthetic.crops())
    assert cuts[-1] > date(2025, 12, 31)  # the live cutoff (last complete week)
    assert full.forecasts
    for f in full.forecasts:
        assert f.cutoff <= complete_by(f.origin)
        assert f.cutoff == cutoff_for(f.origin, cuts)
    assert min(f.origin for f in full.forecasts) >= date(2020, 1, 1) - timedelta(days=6)


def test_forecasts_do_not_change_when_later_data_is_removed(full: Evaluation) -> None:
    """Same forecasts for every origin before the truncation: nothing later leaked in."""
    end = date(2024, 6, 30)
    short = synthetic.truncate(synthetic.crops(), end)
    cut = evaluate.run(
        short,
        synthetic.context(short, last=end),
        data_hash="0xtest",
        seed=0,
        catboost_params=FAST,
    )
    early = {
        (f.crop, f.origin, f.horizon, f.family): f.q
        for f in cut.forecasts
        if f.origin <= end - timedelta(days=7)
    }
    assert len(early) > 100
    for f in full.forecasts:
        key = (f.crop, f.origin, f.horizon, f.family)
        if key in early:
            assert f.q == pytest.approx(early[key], abs=1e-12), key


def test_same_seed_same_forecasts(full: Evaluation) -> None:
    cs = synthetic.crops()
    again = evaluate.run(cs, synthetic.context(cs), data_hash="0xtest", seed=0, catboost_params=FAST)
    assert forecast_hash(again.forecasts) == forecast_hash(full.forecasts)


def test_selection_follows_the_rule_on_validation_mae(full: Evaluation) -> None:
    for h, family in full.selected.items():
        val = {
            m.family: m.mae
            for m in full.metrics
            if m.horizon == h
            and m.period == SELECTION_PERIOD
            and m.crop == ALL_CROPS
            and not m.family.endswith("_raw")
        }
        assert family == select_family(val)


def test_a_single_model_needs_a_clear_margin_over_the_combination() -> None:
    assert select_family({"combo": 10.0, "catboost_resid": 9.98, "naive_seasonal": 10.5}) == "combo"
    assert select_family({"combo": 10.0, "catboost_resid": 9.7, "naive_seasonal": 10.5}) == "catboost_resid"
    # A naive family is not "a single learned model": it wins on any margin.
    assert select_family({"combo": 10.0, "ridge@1": 9.99, "naive_seasonal": 9.9}) == "naive_seasonal"
    assert select_family({"combo": 10.0, "ridge": 10.2}) == "combo"
    assert select_family({"ridge": 10.0, "catboost": 9.9}) == "catboost"  # no combo: plain minimum


def test_metrics_cover_periods_years_and_skill(full: Evaluation) -> None:
    periods = {m.period for m in full.metrics}
    assert {"validation", "test", "holdout", "2023", "2025"} <= periods
    naive = [m for m in full.metrics if m.family == "naive_last" and m.crop == ALL_CROPS]
    assert all(m.skill == pytest.approx(0.0) for m in naive)
    assert {m.family for m in full.metrics} >= {
        "naive_last",
        "naive_seasonal",
        "ridge",
        "catboost",
        "catboost_raw",
        "ridge_resid",
        "catboost_resid",
        "catboost_resid_raw",
        "combo",
    }
    assert full.config["groups"] == ["base", "region", "fx", "supply", "market"]


def test_combo_is_the_mean_of_its_parts_medians(full: Evaluation) -> None:
    by = {(f.family, f.crop, f.origin, f.horizon): f.q[2] for f in full.forecasts}
    checked = 0
    for (family, crop, origin, h), median in by.items():
        if family != "combo":
            continue
        parts = [by[("naive_seasonal", crop, origin, h)], by[("catboost", crop, origin, h)]]
        ridge = by[("ridge", crop, origin, h)]
        if full.config["variants"]["ridge"][str(h)] == "1":
            assert median == pytest.approx((sum(parts) + ridge) / 3)
            checked += 1
    assert checked > 0 or all(v != "1" for v in full.config["variants"]["ridge"].values())


def test_families_restrict_the_candidates() -> None:
    cs = synthetic.crops()
    ev = evaluate.run(
        cs,
        synthetic.context(cs, groups=("base", "fx")),
        data_hash="0xtest",
        seed=0,
        catboost_params=FAST,
        horizons=(1,),
        families=["ridge_resid"],
    )
    assert {f.family for f in ev.forecasts} == {"naive_last", "ridge_resid"}
    assert ev.config["groups"] == ["base", "fx"]
