"""Market quality measures (M7.6.3): are they computed right? Hand-worked tapes for every measure,
then properties on random tapes (Hypothesis)."""

import math

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from citrus.exchange.metrics import (
    BookOrder,
    BookState,
    Settlement,
    TakerOrder,
    Tape,
    Trade,
    by_product,
    quality,
)
from citrus.exchange.metrics.measures import walk, weighted_percentile
from citrus.exchange.metrics.report import markdown, measure

KG = 1_000
P = 10**13  # one tick: 0.01 SIM/kg in wei per gram
PROD = (1, 1)


def price(sim_per_kg: float) -> int:
    return round(sim_per_kg * 100) * P


def state(
    t: float,
    bids: list[tuple[float, float]],
    asks: list[tuple[float, float]],
    *,
    lot: int = 1,
    seq: int = 0,
    who: str = "x",
    open_: bool = True,
) -> BookState:
    """Levels as (SIM/kg, kg)."""
    return BookState(
        t,
        seq,
        lot,
        PROD,
        tuple(BookOrder(price(p), int(g * KG), who) for p, g in bids),
        tuple(BookOrder(price(p), int(g * KG), who) for p, g in asks),
        ref=price(25),
        open=open_,
    )


def trade(
    t: float,
    side: int,
    p: float,
    kg: float,
    bid: float | None,
    ask: float | None,
    *,
    lot: int = 1,
    day: int = 0,
    maker: str = "mm",
    taker: str = "t",
) -> Trade:
    return Trade(
        t,
        0,
        0,
        lot,
        PROD,
        day,
        side,
        price(p),
        int(kg * KG),
        maker,
        taker,
        price(bid) if bid is not None else None,
        price(ask) if ask is not None else None,
        price(25),
    )


# ---------------------------------------------------------------------------- the book


def test_time_weighting_and_presence() -> None:
    # 2 units two-sided, 1 unit one-sided, 1 unit empty: observed until t=4.
    tape = Tape(
        "round",
        0,
        4,
        books=[
            state(0, [(24.0, 10)], [(26.0, 10)]),
            state(2, [(24.0, 10)], []),
            state(3, [], []),
        ],
    )
    q = quality(tape)
    assert q.observed == 4
    assert (q.two_sided_share, q.one_sided_share, q.empty_share) == (0.5, 0.25, 0.25)
    assert q.spread_bps["median"] == pytest.approx(800)  # 2 / 25
    assert q.depth_best_kg == {"bid": pytest.approx(7.5), "ask": pytest.approx(5)}  # 10*3/4, 10*2/4
    events = quality(tape, weighting="events")
    assert events.observed == 3 and events.two_sided_share == pytest.approx(1 / 3)


def test_closed_books_are_not_observed() -> None:
    tape = Tape("round", 0, 10, books=[state(0, [(24.0, 1)], [(26.0, 1)]), state(4, [], [], open_=False)])
    q = quality(tape)
    assert q.observed == 4 and q.two_sided_share == 1


def test_spread_percentiles_are_time_weighted() -> None:
    tape = Tape(
        "round",
        0,
        10,
        books=[
            state(0, [(24.9, 1)], [(25.1, 1)]),  # 80 bps for 9 units
            state(9, [(24.0, 1)], [(26.0, 1)]),  # 800 bps for 1 unit
        ],
    )
    q = quality(tape)
    assert q.spread_bps["median"] == pytest.approx(80)
    assert q.spread_bps["p90"] == pytest.approx(80)
    assert q.spread_bps["mean"] == pytest.approx((80 * 9 + 800) / 10)
    assert weighted_percentile([(1, 1), (2, 1)], 0.95) == 2


def test_depth_within_a_band_of_the_mid() -> None:
    # mid 25; ±2% = [24.5, 25.5]
    tape = Tape(
        "round",
        0,
        1,
        books=[state(0, [(24.9, 5), (24.6, 7), (24.0, 100)], [(25.1, 3), (25.5, 4), (26.0, 50)])],
    )
    band = quality(tape, bands_bps=(200,)).depth_band_kg["200"]
    assert band == {"bid": pytest.approx(12), "ask": pytest.approx(7)}


def test_cost_of_size_walks_the_book() -> None:
    tape = Tape("round", 0, 1, books=[state(0, [(24.9, 5), (24.0, 100)], [(25.1, 5), (26.0, 100)])])
    cost = quality(tape, sizes_g=(10 * KG, 500 * KG)).cost_bps
    # Buying 10 kg: 5 at 25.1 + 5 at 26.0 = VWAP 25.55, 2.2% over the mid of 25.
    assert cost["10"]["buy"] == pytest.approx(220)
    assert cost["10"]["sell"] == pytest.approx(220)  # VWAP 24.45
    assert cost["10"]["round_trip"] == pytest.approx(440)
    assert cost["10"]["fillable_share"] == 1
    assert cost["500"] == {"buy": None, "sell": None, "round_trip": None, "fillable_share": 0}
    assert walk((BookOrder(price(25), 5, "a"),), 6) is None


def test_market_maker_presence() -> None:
    tape = Tape(
        "round",
        0,
        4,
        books=[
            state(0, [(24.9, 1)], [(25.1, 1)], who="mm"),  # mm two-sided, 80 bps, at best
            state(2, [(24.0, 1)], [(26.0, 1)], who="mm"),  # mm two-sided but 800 bps
            state(3, [(24.9, 1)], [(25.1, 1)], who="other"),
        ],
    )
    q = quality(tape, participant="mm", max_spread_bps=500)
    assert q.participant_presence == pytest.approx(0.5)
    assert q.participant_at_best == pytest.approx(0.75)
    assert q.participant_obligation == 0  # 1 kg a side: under the 10 kg minimum


def test_market_maker_obligation_needs_the_minimum_size_at_its_best_prices() -> None:
    # §19: two-sided within 500 bps with at least 10 kg of its own at its best bid and best ask.
    tape = Tape(
        "round",
        0,
        4,
        books=[
            state(0, [(24.9, 10)], [(25.1, 12)], who="mm"),  # 2 units: 10 / 12 kg, meets it
            state(2, [(24.9, 10)], [(25.1, 4)], who="mm"),  # 1 unit: the ask is 4 kg
            state(3, [(24.9, 6), (24.8, 20)], [(25.1, 15)], who="mm"),  # 1 unit: 6 kg at its best bid
        ],
    )
    q = quality(tape, participant="mm")
    assert q.participant_presence == 1
    assert q.participant_obligation == pytest.approx(0.5)
    assert quality(tape, participant="mm", min_size_g=5_000).participant_obligation == pytest.approx(0.75)
    assert quality(tape).participant_obligation is None  # no participant, no measure


# ---------------------------------------------------------------------------- trades


def test_effective_realized_and_impact() -> None:
    # Arrival mid 25 (24.9 / 25.1). A buy at 25.1; one unit later the mid is 25.05.
    tape = Tape(
        "round",
        0,
        5,
        books=[
            state(0, [(24.9, 10)], [(25.1, 10)]),
            state(1, [(25.0, 10)], [(25.1, 10)]),
        ],
        trades=[trade(0, 0, 25.1, 4, 24.9, 25.1)],
    )
    q = quality(tape, horizons=(1,))
    assert q.effective_spread_bps == pytest.approx(80)  # 2 * 0.1 / 25
    rs = q.realized["1"]
    assert rs["realized_bps"] == pytest.approx(2 * (25.1 - 25.05) / 25 * 10_000)
    assert rs["impact_bps"] == pytest.approx(2 * (25.05 - 25.0) / 25 * 10_000)
    assert rs["realized_bps"] + rs["impact_bps"] == pytest.approx(q.effective_spread_bps)  # type: ignore[operator]
    # A sell at the bid: D = -1, the same cost.
    sold = Tape("round", 0, 1, books=tape.books, trades=[trade(0, 1, 24.9, 4, 24.9, 25.1)])
    assert quality(sold).effective_spread_bps == pytest.approx(80)


def test_a_horizon_past_the_observed_window_is_left_out() -> None:
    """M7 review: a tape observed until t=10 does not know the mid 300 s after a trade at t=9; the
    last mid carried forward is not a measurement. The trade counts for 1 s, not for 300 s."""
    tape = Tape(
        "second",
        0,
        10,
        books=[state(0, [(24.9, 10)], [(25.1, 10)]), state(9.5, [(25.0, 10)], [(25.1, 10)])],
        trades=[trade(9, 0, 25.1, 4, 24.9, 25.1)],
    )
    q = quality(tape, horizons=(1, 300))
    assert q.realized["1"]["n"] == 1
    assert q.realized["300"] == {"realized_bps": None, "impact_bps": None, "effective_bps": None, "n": 0.0}
    assert q.effective_spread_bps == pytest.approx(80)  # the trade itself still counts
    # Exactly at the end of the window the horizon is known.
    assert quality(tape, horizons=(1,)).realized["1"]["n"] == 1
    assert (
        quality(Tape("second", 0, 9.5, books=tape.books, trades=tape.trades), horizons=(1,)).realized["1"][
            "n"
        ]
        == 0
    )


def test_trades_without_a_two_sided_book_are_left_out_of_spreads() -> None:
    tape = Tape("round", 0, 1, trades=[trade(0, 0, 25.0, 1, None, 25.0), trade(0, 0, 25.1, 3, 24.9, 25.1)])
    q = quality(tape)
    assert (q.trades, q.quoted_trades) == (2, 1)
    assert q.volume_kg == 4 and q.volume_sim == pytest.approx(25.0 + 25.1 * 3)


def test_slippage_and_fill_ratio() -> None:
    # A 10 kg buy limit 26: 5 at 25.1 and 3 at 25.5 (8 of 10 filled). VWAP 25.25.
    order = TakerOrder(
        0,
        0,
        1,
        PROD,
        "t",
        0,
        price(26),
        10 * KG,
        8 * KG,
        price(25.1) * 5 * KG + price(25.5) * 3 * KG,
        price(24.9),
        price(25.1),
        price(25),
    )
    q = quality(Tape("round", 0, 1, takers=[order]))
    assert q.slippage_bps["vs_mid"] == pytest.approx(100)  # 25.25 vs 25
    assert q.slippage_bps["vs_best"] == pytest.approx((25.25 - 25.1) / 25.1 * 10_000)
    assert q.slippage_bps["vs_ref"] == pytest.approx(100)
    assert q.fill_ratio == pytest.approx(0.8)


def test_price_against_the_reference_and_shares() -> None:
    tape = Tape(
        "round",
        0,
        1,
        trades=[
            trade(0, 0, 26.0, 1, None, None, maker="mm", taker="a"),
            trade(0, 1, 24.0, 3, None, None, maker="b", taker="a"),
        ],
    )
    q = quality(tape)
    assert q.price_vs_ref_bps == pytest.approx((400 * 1 - 400 * 3) / 4)
    assert q.maker_share == {"b": 0.75, "mm": 0.25} and q.taker_share == {"a": 1.0}


def test_amihud_uses_consecutive_trading_days() -> None:
    tape = Tape(
        "round",
        0,
        1,
        trades=[
            trade(0, 0, 25.0, 10, None, None, day=1),
            trade(0, 0, 26.0, 10, None, None, day=2),
            trade(0, 0, 30.0, 10, None, None, day=4),  # day 3 has no trade: day 4 is not used
        ],
    )
    q = quality(tape)
    assert q.amihud == pytest.approx(math.log(26 / 25) / 260 * 1e6)


# ---------------------------------------------------------------------------- settlement


def test_latency_by_stage() -> None:
    s = [
        Settlement(1, 1, PROD, 0, 1, 2, 4, "settled"),
        Settlement(2, 1, PROD, 0, 1, 3, 10, "settled"),
        Settlement(3, 1, PROD, 5, 6, 7, 8, "busted"),
        Settlement(4, 1, PROD, 9, None, None, None, "matched"),
    ]
    q = quality(Tape("second", 0, 10, settlements=s))
    lat = q.latency["match_to_settled"]
    assert (lat["p50"], lat["p95"], lat["max"], lat["n"]) == (4, 10, 10, 3)
    assert q.latency["sent_to_settled"]["max"] == 7
    assert q.busted_share == pytest.approx(1 / 3) and q.unsettled == 1


# ---------------------------------------------------------------------------- products and reports


def test_a_product_weights_its_lots_by_time() -> None:
    tape = Tape(
        "round",
        0,
        10,
        books=[
            state(0, [(24.9, 1)], [(25.1, 1)], lot=1),  # 80 bps for 10 units
            state(8, [(24.0, 1)], [(26.0, 1)], lot=2),  # 800 bps for 2 units
        ],
    )
    q = by_product(tape)[PROD]
    assert q.observed == 12
    assert q.spread_bps["mean"] == pytest.approx((80 * 10 + 800 * 2) / 12)


def test_empty_tapes_give_none_not_zero() -> None:
    q = quality(Tape("round", 0, 1))
    assert q.two_sided_share is None and q.spread_bps == {} and q.effective_spread_bps is None
    one_sided = quality(Tape("round", 0, 1, books=[state(0, [(24.0, 1)], [])]))
    assert one_sided.spread_bps == {"mean": None, "median": None, "p90": None}
    assert one_sided.cost_bps["50"]["fillable_share"] is None


def test_reports_render() -> None:
    tape = Tape(
        "round", 0, 4, books=[state(0, [(24.9, 10)], [(25.1, 10)])], trades=[trade(0, 0, 25.1, 4, 24.9, 25.1)]
    )
    out = measure(tape, horizons=(1,))
    assert out["products"][0]["trades"] == 1 and out["lots"][0]["lot_id"] == 1
    table = markdown(tape, by_product(tape, horizons=(1,)), horizon="1")
    assert "| ürün 1 · kalite 1 | 4 | %100 |" in table


# ---------------------------------------------------------------------------- properties

ticks = st.integers(2_000, 3_000)


@st.composite
def books(draw: st.DrawFn) -> BookState:
    mid = draw(ticks)
    bids = sorted({mid - draw(st.integers(1, 300)) for _ in range(draw(st.integers(0, 4)))}, reverse=True)
    asks = sorted({mid + draw(st.integers(0, 300)) for _ in range(draw(st.integers(0, 4)))})
    return BookState(
        draw(st.integers(0, 50)),
        0,
        draw(st.integers(1, 3)),
        PROD,
        tuple(BookOrder(b * P, draw(st.integers(1, 80 * KG)), "x") for b in bids),
        tuple(BookOrder(a * P, draw(st.integers(1, 80 * KG)), "x") for a in asks),
    )


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(books(), max_size=12),
    st.lists(
        st.tuples(
            st.integers(0, 50),
            st.sampled_from([0, 1]),
            ticks,
            st.integers(1, 30 * KG),
            ticks,
            st.integers(0, 50),
        ),
        max_size=8,
    ),
)
def test_properties(states: list[BookState], raw_trades: list[tuple[int, int, int, int, int, int]]) -> None:
    trades = [
        Trade(
            t, 0, i, 1, PROD, 0, side, p * P, g, "m", "t", min(a, b) * P - P, max(a, b) * P + P, 25 * P * 100
        )
        for i, (t, side, p, g, a, b) in enumerate(raw_trades)
    ]
    tape = Tape("round", 0, 60, books=sorted(states, key=lambda s: s.t), trades=trades)
    q = quality(tape, horizons=(1, 5), sizes_g=(1 * KG, 10 * KG, 50 * KG), bands_bps=(50, 200, 1_000))
    for share in (q.two_sided_share, q.one_sided_share, q.empty_share):
        assert share is None or 0 <= share <= 1 + 1e-9
    if q.two_sided_share is not None:
        assert q.two_sided_share + q.one_sided_share + q.empty_share == pytest.approx(1)  # type: ignore[operator]
    for v in q.spread_bps.values():
        assert v is None or v > 0  # an uncrossed book
    for side in ("bid", "ask"):
        depths = [q.depth_band_kg.get(b, {}).get(side) for b in ("50", "200", "1000")]
        if None not in depths:
            assert depths == sorted(depths)  # wider band, more depth  # type: ignore[type-var]
    trips = [q.cost_bps.get(s, {}).get("round_trip") for s in ("1", "10", "50")]
    shares = [q.cost_bps.get(s, {}).get("fillable_share") for s in ("1", "10", "50")]
    if None not in shares:
        assert shares == sorted(shares, reverse=True)  # type: ignore[type-var]
    assert all(t is None or t >= 0 for t in trips)
    # Effective = realized + impact over the same trades.
    for r in q.realized.values():
        if r["n"]:
            assert r["realized_bps"] + r["impact_bps"] == pytest.approx(r["effective_bps"], abs=1e-6)  # type: ignore[operator]
    assert quality(tape, horizons=(1, 5)) == quality(tape, horizons=(1, 5))


def test_a_window_carries_the_book_in_and_keeps_what_happened_within() -> None:
    tape = Tape(
        "round",
        0,
        10,
        books=[
            state(0, [(24.0, 1)], [(26.0, 1)]),
            state(3, [(24.9, 1)], [(25.1, 1)]),
            state(8, [], []),
        ],
        trades=[trade(2, 0, 26.0, 1, 24.0, 26.0), trade(5, 0, 25.1, 2, 24.9, 25.1)],
        settlements=[
            Settlement(1, 1, PROD, 5, 5, 6, 6, "settled"),
            Settlement(0, 1, PROD, 2, 2, 3, 3, "settled"),
        ],
    )
    w = tape.window(4, 9)
    assert (w.start_t, w.end_t) == (4, 9)
    assert [(b.t, b.best_bid) for b in w.books] == [(4, price(24.9)), (8, None)]
    assert [t.price for t in w.trades] == [price(25.1)] and [s.fill_id for s in w.settlements] == [1]
    q = quality(w)
    assert q.observed == 5 and q.two_sided_share == 0.8  # two-sided from 4 to 8, empty from 8 to 9
