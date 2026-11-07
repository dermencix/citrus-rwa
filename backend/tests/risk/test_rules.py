from dataclasses import replace

import numpy as np
import pytest

from citrus.risk import rules
from citrus.risk.params import MAX_TOTAL_LOSS, PROFILES, bounds, profile, swept
from tests.risk import synthetic

BASE = np.array([0.6, 0.3, 0.1])
SATSUMA = PROFILES["satsuma"]
ORANGE = PROFILES["orange"]
POMEGRANATE = PROFILES["pomegranate"]


def test_degree_hours_count_only_below_the_corrected_threshold() -> None:
    temps, _ = synthetic.arrays(3, frost={1: -2.0, 2: 0.0})
    # satsuma: t_crit -2.2 with grid bias -1 => grid temperatures below -1.2 count.
    dh = rules.degree_hours(temps, SATSUMA)
    assert dh[0, 0] == 0.0
    assert dh[0, 1] == pytest.approx(5 * 0.8)
    assert dh[0, 2] == 0.0


def test_a_frost_night_hits_only_fruit_still_on_the_tree() -> None:
    temps, rain = synthetic.arrays(40, frost={20: -4.0})
    path = rules.path(SATSUMA, temps, rain, 0, BASE, rain_block_mm=2)
    s = path.survival[0]
    assert s[19] == pytest.approx(1.0)
    expected = 1 - min(SATSUMA.frost_max_day, SATSUMA.k_loss * 5 * 2.8)
    assert s[20] == pytest.approx(expected)
    assert np.all(np.diff(s) <= 1e-12)  # never grows back
    assert path.grades[0, 25, 2] > path.grades[0, 19, 2]  # frost damage moves fruit toward C


def test_frost_before_the_window_still_counts() -> None:
    temps, rain = synthetic.arrays(40, frost={5: -4.0})
    path = rules.path(ORANGE, temps, rain, 10, BASE, rain_block_mm=2)
    assert path.survival.shape == (1, 30)
    assert path.survival[0, 0] < 1.0


def test_grades_sum_to_one_and_loss_is_capped() -> None:
    temps, rain = synthetic.arrays(60, frost={i: -12.0 for i in range(10, 50)})
    path = rules.path(SATSUMA, temps, rain, 0, BASE, rain_block_mm=2)
    assert np.allclose(path.grades.sum(axis=-1), 1.0)
    assert path.survival.min() == pytest.approx(1 - MAX_TOTAL_LOSS)


def test_maturity_early_c_and_late_decline() -> None:
    temps, rain = synthetic.arrays(100)
    path = rules.path(SATSUMA, temps, rain, 0, BASE, rain_block_mm=2)
    c = path.grades[0, :, 2]
    s = path.survival[0]
    assert c[0] == pytest.approx(BASE[2] + SATSUMA.immature_c * (BASE[0] + BASE[1]))
    assert c[30] == pytest.approx(BASE[2])  # mature and not yet over-ripe
    assert s[59] == pytest.approx(1.0) and s[99] < 1.0  # drop after overripe_from = 0.6
    assert path.grades[0, 99, 0] < BASE[0]


def test_cracking_needs_a_dry_spell_before_heavy_rain() -> None:
    temps, rain = synthetic.arrays(40, rain={30: 25.0})
    no_late_drop = replace(POMEGRANATE, overripe_from=1.0)
    path = rules.path(no_late_drop, temps, rain, 0, BASE, rain_block_mm=2)
    assert path.cracked[0].tolist().index(True) == 30
    assert path.survival[0, 30] == pytest.approx(1 - POMEGRANATE.crack_loss)
    wet = rain.copy()
    wet[0, 15] = 5.0  # breaks the dry spell
    assert not rules.path(POMEGRANATE, temps, wet, 0, BASE, rain_block_mm=2).cracked.any()
    assert not rules.path(ORANGE, temps, rain, 0, BASE, rain_block_mm=2).cracked.any()


def test_rain_days_are_not_harvestable() -> None:
    temps, rain = synthetic.arrays(5, rain={2: 2.0, 3: 1.9})
    h = rules.path(ORANGE, temps, rain, 0, BASE, rain_block_mm=2).harvestable[0]
    assert h.tolist() == [True, True, False, True, True]


def test_paths_are_vectorized_over_years() -> None:
    temps, rain = synthetic.arrays(30, frost={10: -5.0}, years=3)
    temps[1] = 10.0
    path = rules.path(SATSUMA, temps, rain, 0, BASE, rain_block_mm=2)
    assert path.survival.shape == (3, 30)
    assert path.survival[1, -1] > path.survival[0, -1]
    assert path.survival[0, -1] == pytest.approx(path.survival[2, -1])


def test_profiles_and_ranges() -> None:
    p = profile("satsuma", {"k_loss": 0.03})
    assert p.k_loss == 0.03 and p.t_crit == SATSUMA.t_crit
    with pytest.raises(ValueError, match="unknown risk profile"):
        profile("banana")
    with pytest.raises(ValueError, match="unknown risk parameter"):
        profile("satsuma", {"colour": 1})
    assert bounds(SATSUMA, "t_crit") == (SATSUMA.t_crit - 1, SATSUMA.t_crit + 1)
    assert "crack_loss" in swept(POMEGRANATE) and "crack_loss" not in swept(ORANGE)
    colder = replace(SATSUMA, t_crit=SATSUMA.t_crit + 1)  # a warmer threshold is reached sooner
    temps, rain = synthetic.arrays(10, frost={5: -2.0})
    assert (
        rules.path(colder, temps, rain, 0, BASE, 2).survival[0, -1]
        < rules.path(SATSUMA, temps, rain, 0, BASE, 2).survival[0, -1]
    )
