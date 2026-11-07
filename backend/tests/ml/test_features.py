"""As-of guarantees of the feature builder: nothing after the origin (or after the cutoff, for the
seasonal profile) can change a row's features, in every feature group."""

import math
from datetime import date, timedelta

import numpy as np

from citrus.ml.features import (
    ALL_GROUPS,
    BASE_FEATURES,
    HORIZONS,
    Context,
    CropWeeks,
    Profile,
    Supply,
    Weather,
    build_frame,
    complete_by,
    feature_names,
    origin_features,
    target_week,
    training_origins,
)
from tests.ml import synthetic


def _perturb_after(cs: list[CropWeeks], last: date, factor: float = 3.0) -> list[CropWeeks]:
    return [
        CropWeeks(
            code=c.code,
            price={w: (p * factor if w > last else p) for w, p in c.price.items()},
            volume={w: (v * factor if w > last else v) for w, v in c.volume.items()},
            days={w: (1 if w > last else d) for w, d in c.days.items()},
        )
        for c in cs
    ]


def _weather_after(w: Weather, last: date) -> Weather:
    return {d: ((v[0] or 0) + 9, (v[1] or 0) - 9, (v[2] or 0) + 9) if d > last else v for d, v in w.items()}


def _context_after(ctx: Context, cs: list[CropWeeks], last: date) -> Context:
    """Everything a feature must not see at origin `last` is changed."""
    return Context(
        weather=_weather_after(ctx.weather, last),
        groups=ctx.groups,
        regions={k: _weather_after(v, last) for k, v in ctx.regions.items()},
        fx={d: (v * 2 if d > last else v) for d, v in ctx.fx.items()},
        # CPI of the origin's month and the one before are not published yet at the origin.
        cpi={
            m: (v * 2 if m > date(last.year, last.month, 1) - timedelta(days=32) else v)
            for m, v in ctx.cpi.items()
        },
        supply={
            code: Supply(
                production={y: (v * 2 if date(y + 1, 1, 1) > last else v) for y, v in s.production.items()},
                exports={y: (v * 2 if date(y + 1, 1, 1) > last else v) for y, v in s.exports.items()},
            )
            for code, s in ctx.supply.items()
        },
        crops=cs,
    )


def _same(a: list[float], b: list[float]) -> bool:
    return all((math.isnan(x) and math.isnan(y)) or x == y for x, y in zip(a, b, strict=True))


def test_features_ignore_everything_after_the_origin() -> None:
    cs = synthetic.crops()
    ctx = synthetic.context(cs)
    cutoff = date(2022, 12, 31)
    profile = Profile.build(cs, cutoff)
    checked = 0
    for c in cs:
        for w in [o for o in c.origins if date(2023, 1, 1) <= o <= date(2023, 12, 31)][::5]:
            later = _perturb_after(cs, w)
            changed = next(x for x in later if x.code == c.code)
            later_ctx = _context_after(ctx, later, w)
            for h in HORIZONS:
                a = origin_features(c, w, h, profile, ctx)
                assert len(a) == len(feature_names(ALL_GROUPS))
                assert _same(a, origin_features(changed, w, h, profile, later_ctx)), (c.code, w, h)
                checked += 1
    assert checked > 20


def test_every_group_produces_values() -> None:
    cs = synthetic.crops()
    ctx = synthetic.context(cs)
    c = cs[0]
    w = next(o for o in c.origins if o >= date(2023, 2, 1))
    row = origin_features(c, w, 4, Profile.build(cs, date(2022, 12, 31)), ctx)
    names = feature_names(ALL_GROUPS)
    values = dict(zip(names, row, strict=True))
    for name in (
        "reg_frost_season",
        "fx_ret_13",
        "fx_real_52",
        "sup_prod_anom",
        "mkt_volume_yoy",
        "trade_days",
    ):
        assert not math.isnan(values[name]), name
    # Feb 2023: the 2022/23 crop estimate is out (from 1 Jan 2023), and it is the current season.
    assert values["sup_current"] == 1.0


def test_supply_of_a_season_is_used_only_from_january() -> None:
    cs = synthetic.crops()
    ctx = synthetic.context(cs)
    c = cs[0]
    profile = Profile.build(cs, date(2022, 12, 31))
    names = feature_names(ALL_GROUPS)
    december = next(o for o in c.origins if date(2022, 12, 1) <= o <= date(2022, 12, 25))
    row = dict(zip(names, origin_features(c, december, 1, profile, ctx), strict=True))
    assert row["sup_current"] == 0.0  # 2022/23 not out yet: last season's figure is used
    s = ctx.supply[c.code]
    assert row["sup_prod_yoy"] == math.log(s.production[2021] / s.production[2020])


def test_base_columns_come_first_in_every_group_set() -> None:
    for groups in (("base",), ALL_GROUPS, ("fx",), ("market", "region")):
        assert feature_names(groups)[: len(BASE_FEATURES)] == BASE_FEATURES


def test_profile_ignores_weeks_not_complete_by_the_cutoff() -> None:
    cs = synthetic.crops()
    cutoff = date(2021, 12, 31)
    a = Profile.build(cs, cutoff)
    # 2021-12-27 ends on 2022-01-02: not complete by the cutoff, so it may change freely.
    b = Profile.build(_perturb_after(cs, date(2021, 12, 26)), cutoff)
    assert a.shape == b.shape
    c = Profile.build(_perturb_after(cs, date(2021, 6, 1)), cutoff)
    assert a.shape != c.shape  # the check above is not vacuous


def test_training_rows_have_known_targets_only() -> None:
    cs = synthetic.crops()
    cutoff = date(2020, 12, 31)
    for h in HORIZONS:
        origins = training_origins(cs, h, cutoff)
        assert any(origins.values())
        for c in cs:
            for w in origins[c.code]:
                assert complete_by(target_week(w, h)) <= cutoff
                assert target_week(w, h) in c.price


def test_frame_targets_are_log_ratios_and_unknown_targets_are_nan() -> None:
    cs = synthetic.crops()
    c = cs[0]
    origins = {c.code: [c.origins[10], c.origins[-1]]}
    ctx = Context(weather=synthetic.weather())
    frame = build_frame(cs, 4, Profile.build(cs, date(2019, 12, 31)), ctx, origins)
    assert frame.X.shape == (2, len(BASE_FEATURES))
    w = c.origins[10]
    assert frame.y[0] == math.log(c.price[w + timedelta(weeks=4)] / c.price[w])
    assert np.isnan(frame.y[1])  # four weeks after the last week are not in the data
