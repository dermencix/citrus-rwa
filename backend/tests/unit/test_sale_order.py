"""Order in which queued sellers reach the Hal (`hal.sale_order`, M4 review)."""

from pathlib import Path

from citrus.simulation.runner import seller_order
from citrus.simulation.scenario import load_scenario_v2, scenario_hash

SMALL = Path(__file__).resolve().parents[1] / "fixtures" / "scenario-small.yaml"
WAITING = [("zeynep", 3), ("ali", 7), ("ali", 2), ("buyer", 5)]
SINCE = {("zeynep", 3): (4, 1), ("ali", 7): (9, 4), ("ali", 2): (6, 3), ("buyer", 5): (4, 2)}


def test_key_order_is_the_m4_order() -> None:
    assert seller_order(WAITING, SINCE, "key", 42, 10) == sorted(WAITING)


def test_fifo_serves_who_waited_longest_first() -> None:
    assert seller_order(WAITING, SINCE, "fifo", 42, 10) == [
        ("zeynep", 3),
        ("buyer", 5),
        ("ali", 2),
        ("ali", 7),
    ]


def test_shuffled_is_a_seeded_permutation_that_changes_daily() -> None:
    days = [tuple(seller_order(WAITING, SINCE, "shuffled", 42, d)) for d in range(20)]
    assert all(sorted(d) == sorted(WAITING) for d in days)
    assert days[0] == tuple(seller_order(list(reversed(WAITING)), SINCE, "shuffled", 42, 0))  # input order
    assert len(set(days)) > 1  # not the same order every day
    firsts = {d[0][0] for d in days}
    assert len(firsts) > 1  # the first place moves between accounts


def test_sale_order_is_hashed_only_when_set() -> None:
    sc = load_scenario_v2(SMALL)
    assert scenario_hash(sc.model_copy(update={"hal": sc.hal.model_copy(update={"sale_order": None})})) == (
        scenario_hash(sc)
    )
    fifo = sc.model_copy(update={"hal": sc.hal.model_copy(update={"sale_order": "fifo"})})
    assert scenario_hash(fifo) != scenario_hash(sc)
