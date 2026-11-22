"""The market maker strategy (M7.6.1): are the orders right? Exact prices on hand-checked cases,
then the invariants on random snapshots (Hypothesis)."""

from dataclasses import replace

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from citrus.bots.market_maker import (
    HalProduct,
    Level,
    LotView,
    OwnOrder,
    PendingFill,
    Plan,
    Snapshot,
    _others,  # pyright: ignore[reportPrivateUsage]
    ceil_tick,
    floor_tick,
    hal_total,
    max_buy_grams,
    plan,
)
from citrus.bots.params import KG, RANGES, SIM, MarketMakerParams
from citrus.exchange.checks import buy_cost
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, PRICE_TICK, SELL
from citrus.indexer.handlers.sim import UNLIMITED

BPS = 10_000
P = MarketMakerParams()
REF = 25 * SIM // KG  # 25 SIM/kg in SIM-wei per gram


def per_kg(price_per_gram: int) -> float:
    return price_per_gram * KG / SIM


def lot(
    lot_id: int = 1, *, inv: int = 0, expiry: int = 100, crop: int = 1, grade: int = 1, **kw: object
) -> LotView:
    return LotView(
        lot_id=lot_id,
        crop_id=crop,
        grade=grade,
        expiry_day=expiry,
        book_open=bool(kw.get("book_open", True)),
        bids=tuple(kw.get("bids", ())),  # type: ignore[arg-type]
        asks=tuple(kw.get("asks", ())),  # type: ignore[arg-type]
        inventory_g=inv,
    )


def product(*, ref: int = REF, limit: int = 1_000 * KG, slope: int = 4_000, bought: int = 0) -> HalProduct:
    return HalProduct(ref, limit, slope, bought)


def snap(
    *lots: LotView,
    day: int = 10,
    hal: dict[tuple[int, int], HalProduct] | None = None,
    feed: dict[tuple[int, int], int] | None = None,
    orders: tuple[OwnOrder, ...] = (),
    pending: tuple[PendingFill, ...] = (),
    sim: int = 1_000_000 * SIM,
    allowance: int = UNLIMITED,
    hal_budget: int = 1_000_000 * SIM,
) -> Snapshot:
    return Snapshot(
        day=day,
        fee_bps=100,
        sim_balance=sim,
        sim_allowance=allowance,
        hal_budget=hal_budget,
        hal=hal or {},
        lots=lots or (lot(),),
        orders=orders,
        pending=pending,
        feed={(1, 1): REF} if feed is None else feed,
    )


def side(pl: Plan, s: int, lot_id: int = 1) -> list[tuple[float, int]]:
    return [(per_kg(q.price_per_gram), q.amount) for q in pl.place if q.side == s and q.lot_id == lot_id]


def as_orders(pl: Plan, start: int = 0) -> tuple[OwnOrder, ...]:
    """The plan's quotes as if they now rested in the book."""
    return tuple(
        OwnOrder(f"0x{start + i:064x}", q.lot_id, q.side, q.price_per_gram, q.amount, q.valid_until_day)
        for i, q in enumerate(pl.place)
    )


def with_own_orders(lv: LotView, before: tuple[OwnOrder, ...], after: tuple[OwnOrder, ...]) -> LotView:
    """The lot's book once `before` (the bot's orders) are replaced by `after`."""

    def merge(levels: tuple[Level, ...], side: int) -> tuple[Level, ...]:
        grams: dict[int, int] = {}
        for x in _others(levels, [o for o in before if o.lot_id == lv.lot_id], side):
            grams[x.price_per_gram] = grams.get(x.price_per_gram, 0) + x.grams
        for o in after:
            if o.lot_id == lv.lot_id and o.side == side:
                grams[o.price_per_gram] = grams.get(o.price_per_gram, 0) + o.remaining
        return tuple(Level(pr, g) for pr, g in sorted(grams.items(), reverse=side == BUY))

    return replace(lv, bids=merge(lv.bids, BUY), asks=merge(lv.asks, SELL))


# ---------------------------------------------------------------------------- invariants


def check_invariants(s: Snapshot, p: MarketMakerParams, pl: Plan) -> None:
    own = {o.order_hash: o for o in s.orders}
    assert set(pl.keep).isdisjoint(pl.cancel)
    assert set(pl.keep) | set(pl.cancel) == set(own), "every open order is either kept or cancelled"
    assert len(set(pl.cancel)) == len(pl.cancel)

    lots = {lv.lot_id: lv for lv in s.lots}
    final = [(o.lot_id, o.side, o.price_per_gram, o.remaining) for h, o in own.items() if h in pl.keep]
    final += [(q.lot_id, q.side, q.price_per_gram, q.amount) for q in pl.place]

    for q in pl.place:
        lv = lots[q.lot_id]
        assert q.price_per_gram > 0 and q.price_per_gram % PRICE_TICK == 0
        assert q.amount >= MIN_ORDER_GRAMS
        assert s.day <= q.valid_until_day <= lv.expiry_day
        assert q.valid_until_day <= s.day + p.order_life_days
        # Post-only: a new quote never crosses someone else's order.
        mine = [o for o in s.orders if o.lot_id == q.lot_id]
        if q.side == BUY:
            others = [
                x.price_per_gram
                for x in lv.asks
                if x.grams
                > sum(o.remaining for o in mine if o.side == SELL and o.price_per_gram == x.price_per_gram)
            ]
            assert all(q.price_per_gram < a for a in others)
            assert lv.expiry_day - s.day > p.stop_buy_days
        else:
            others = [
                x.price_per_gram
                for x in lv.bids
                if x.grams
                > sum(o.remaining for o in mine if o.side == BUY and o.price_per_gram == x.price_per_gram)
            ]
            assert all(q.price_per_gram > b for b in others)

    pending_cost = sum(f.cost for f in s.pending if f.side == BUY)
    budget = min(p.capital_cap_wei, s.sim_balance, s.sim_allowance)
    bid_notional = sum(price * grams for _, sd, price, grams in final if sd == BUY)
    if bid_notional:
        assert buy_cost(bid_notional, s.fee_bps) + pending_cost <= budget, "capital"
    assert pl.buy_commitment == (buy_cost(bid_notional, s.fee_bps) if bid_notional else 0) + pending_cost

    total_position = 0
    total_bids = 0
    for lot_id, lv in lots.items():
        bought = sum(f.amount for f in s.pending if f.lot_id == lot_id and f.side == BUY)
        sold = sum(f.amount for f in s.pending if f.lot_id == lot_id and f.side == SELL)
        position = max(0, lv.inventory_g + bought - sold)
        bids = [(price, g) for li, sd, price, g in final if li == lot_id and sd == BUY]
        asks = [(price, g) for li, sd, price, g in final if li == lot_id and sd == SELL]
        if bids:
            assert position + sum(g for _, g in bids) <= p.inv_cap_lot_g, "lot inventory cap"
        assert sum(g for _, g in asks) <= max(0, lv.inventory_g - sold), "no short sales"
        if bids and asks:
            assert max(b for b, _ in bids) < min(a for a, _ in asks), "own quotes never cross"
        total_position += position
        total_bids += sum(g for _, g in bids)
    if total_bids:
        assert total_position + total_bids <= p.inv_cap_total_g, "total inventory cap"

    used: dict[tuple[int, int], int] = {}
    paid = 0
    for sale in pl.hal_sales:
        lv = lots[sale.lot_id]
        assert 0 < sale.grams <= lv.inventory_g
        assert not any(o.lot_id == sale.lot_id for o in s.orders)
        assert not any(f.lot_id == sale.lot_id for f in s.pending)
        assert not any(q.lot_id == sale.lot_id for q in pl.place)
        assert sale.min_price_per_gram * sale.grams <= sale.expected_total
        key = (lv.crop_id, lv.grade)
        used[key] = used.get(key, 0) + sale.grams
        paid += sale.expected_total
    for key, grams in used.items():
        assert grams <= s.hal[key].room_g
    assert paid <= s.hal_budget


# ---------------------------------------------------------------------------- exact cases


def test_empty_inventory_quotes_a_bid_ladder_only() -> None:
    pl = plan(snap(), P)
    # 25 SIM/kg * (1 - 1.5%, 2.5%, 3.5%), rounded down to 0.01 SIM/kg.
    assert side(pl, BUY) == [(24.62, 20 * KG), (24.37, 20 * KG), (24.12, 20 * KG)]
    assert side(pl, SELL) == []
    assert all(q.valid_until_day == 11 for q in pl.place)
    check_invariants(snap(), P, pl)


def test_inventory_skews_both_sides_down() -> None:
    s = snap(lot(inv=60 * KG))
    pl = plan(s, P)
    # position 60 kg of 500 -> 12% of the 2% maximum skew = 24 bps lower on both sides.
    assert side(pl, BUY) == [(24.56, 20 * KG), (24.31, 20 * KG), (24.06, 20 * KG)]
    assert side(pl, SELL) == [(25.32, 20 * KG), (25.57, 20 * KG), (25.82, 20 * KG)]
    check_invariants(s, P, pl)


def test_bids_round_down_and_asks_round_up() -> None:
    assert floor_tick(PRICE_TICK * 7 + 1) == PRICE_TICK * 7
    assert ceil_tick(PRICE_TICK * 7 + 1) == PRICE_TICK * 8
    assert ceil_tick(PRICE_TICK * 7) == PRICE_TICK * 7


def test_skew_is_monotone_in_inventory() -> None:
    prev_bid, prev_ask = None, None
    for kg in (5, 50, 150, 300, 499):
        pl = plan(snap(lot(inv=kg * KG)), P)
        bid = max(q.price_per_gram for q in pl.place if q.side == BUY)
        ask = min(q.price_per_gram for q in pl.place if q.side == SELL)
        if prev_bid is not None:
            assert bid <= prev_bid and ask <= prev_ask  # pyright: ignore[reportOperatorIssue]
        prev_bid, prev_ask = bid, ask


def test_full_lot_inventory_stops_bids() -> None:
    pl = plan(snap(lot(inv=500 * KG)), P)
    assert side(pl, BUY) == []
    assert len(side(pl, SELL)) == 3


def test_partly_full_lot_shrinks_the_last_bid() -> None:
    p = replace(P, inv_cap_lot_g=30 * KG)
    pl = plan(snap(), p)
    assert [g for _, g in side(pl, BUY)] == [20 * KG, 10 * KG]


def test_total_cap_counts_every_lot() -> None:
    p = replace(P, inv_cap_lot_g=100 * KG, inv_cap_total_g=110 * KG)
    s = snap(lot(1, inv=90 * KG), lot(2, expiry=50))
    pl = plan(s, p)
    # 20 kg of total room: lot 1 (later expiry, ranked first) has 10 kg of its own; lot 2 gets the rest.
    assert [(q.lot_id, q.amount) for q in pl.place if q.side == BUY] == [(1, 10 * KG), (2, 10 * KG)]
    check_invariants(s, p, pl)


def test_capital_trims_the_deepest_levels_first() -> None:
    s = snap(sim=600 * SIM)
    pl = plan(s, P)
    amounts = [g for _, g in side(pl, BUY)]
    assert amounts[0] == 20 * KG and 0 < amounts[1] < 20 * KG and len(amounts) == 2
    assert pl.buy_commitment <= 600 * SIM
    check_invariants(s, P, pl)


def test_unsettled_buys_use_up_capital() -> None:
    s = snap(sim=600 * SIM, pending=(PendingFill(1, BUY, 20 * KG, 590 * SIM),))
    pl = plan(s, P)
    assert side(pl, BUY) == []  # 10 SIM left: less than 1 kg
    check_invariants(s, P, pl)


def test_no_sim_no_bids_and_allowance_counts() -> None:
    assert side(plan(snap(sim=0), P), BUY) == []
    assert side(plan(snap(allowance=0), P), BUY) == []


def test_max_buy_grams_is_the_largest_that_fits() -> None:
    for price, notional, pending, budget in [
        (REF, 0, 0, 500 * SIM),
        (REF + PRICE_TICK, 123 * SIM, 7 * SIM, 999 * SIM),
        (3 * PRICE_TICK, 0, 0, 10**15 + 3),
    ]:
        g = max_buy_grams(price, notional, pending, budget, 100)
        assert buy_cost(notional + price * g, 100) + pending <= budget
        assert buy_cost(notional + price * (g + 1), 100) + pending > budget


def test_commitment_matches_the_api_rule() -> None:
    # checks.buy_cost: value plus the 1% taker fee, rounded up (shared with web buyNeed).
    assert buy_cost(1_000 * SIM, 100) == 1_010 * SIM
    assert buy_cost(1, 100) == 2
    assert buy_cost(99, 100) == 100
    s = snap(
        lot(1),
        lot(2, crop=2),
        feed={(1, 1): REF, (2, 1): REF * 2},
        pending=(PendingFill(1, BUY, KG, 30 * SIM),),
    )
    pl = plan(s, P)
    notional = sum(q.price_per_gram * q.amount for q in pl.place if q.side == BUY)
    assert pl.buy_commitment == buy_cost(notional, 100) + 30 * SIM


def test_sells_never_exceed_free_inventory() -> None:
    s = snap(lot(inv=35 * KG), pending=(PendingFill(1, SELL, 10 * KG, 0),))
    pl = plan(s, P)
    assert [g for _, g in side(pl, SELL)] == [20 * KG, 5 * KG]
    check_invariants(s, P, pl)


def test_less_than_a_kilo_is_not_quoted() -> None:
    pl = plan(snap(lot(inv=KG - 1)), P)
    assert side(pl, SELL) == []


# ---------------------------------------------------------------------------- the Hal


def test_no_bids_where_the_hal_pays_more_than_the_minimum_edge() -> None:
    # A fresh Hal quota pays 99.6% of the reference for 20 kg; the bot keeps at least 0.5%.
    s = snap(hal={(1, 1): product()}, feed={})
    pl = plan(s, P)
    assert side(pl, BUY) == []
    check_invariants(s, P, pl)


def test_bid_is_lifted_one_tick_above_the_hal() -> None:
    hal = product(bought=10 * KG)
    total = hal_total(hal, 20 * KG, 10**30)
    assert total is not None and total == 20 * KG * (REF * 992 // 1000)  # 99.2%
    s = snap(hal={(1, 1): hal}, feed={})
    pl = plan(s, P)
    # Level 0 competes at 24.81; deeper levels would sit under the Hal, so they are left out.
    assert side(pl, BUY) == [(24.81, 20 * KG)]
    check_invariants(s, P, pl)


def test_a_busy_hal_leaves_the_ladder_alone() -> None:
    s = snap(hal={(1, 1): product(bought=500 * KG)}, feed={})
    assert side(plan(s, P), BUY) == [(24.62, 20 * KG), (24.37, 20 * KG), (24.12, 20 * KG)]


def test_hal_reference_wins_over_the_feed() -> None:
    s = snap(hal={(1, 1): product(ref=REF * 2, bought=500 * KG)}, feed={(1, 1): REF})
    assert side(plan(s, P), BUY)[0][0] == pytest.approx(49.25)


def test_asks_never_go_under_the_hal() -> None:
    # Exit window: asks come down 2%, but a fresh Hal pays 99.6% for 20 kg.
    s = snap(lot(inv=40 * KG, expiry=13), hal={(1, 1): product()}, feed={})
    pl = plan(s, P)
    hal = hal_total(product(), 20 * KG, 10**30)
    assert hal is not None
    assert min(q.price_per_gram for q in pl.place if q.side == SELL) * 20 * KG >= hal
    check_invariants(s, P, pl)


def test_no_anchor_no_quotes() -> None:
    s = snap(lot(inv=50 * KG), feed={})
    assert plan(s, P).place == ()
    s = snap(lot(inv=50 * KG), hal={(1, 1): product(ref=0)}, feed={})
    assert plan(s, P).place == ()


# ---------------------------------------------------------------------------- the book


def test_post_only_stays_behind_the_other_side() -> None:
    # Someone sells at 24.50: the bid ladder must stay below it.
    s = snap(lot(asks=[Level(2450 * PRICE_TICK, 5 * KG)]))
    pl = plan(s, P)
    assert side(pl, BUY) == [(24.49, 20 * KG), (24.37, 20 * KG), (24.12, 20 * KG)]
    check_invariants(s, P, pl)
    # Someone bids 25.50: asks start above it.
    s = snap(lot(inv=40 * KG, bids=[Level(2550 * PRICE_TICK, 5 * KG)]))
    pl = plan(s, P)
    assert side(pl, SELL)[0][0] == pytest.approx(25.51)
    check_invariants(s, P, pl)


def test_own_orders_do_not_count_as_the_other_side() -> None:
    first = plan(snap(lot(inv=40 * KG)), P)
    own = as_orders(first)
    book = lot(
        inv=40 * KG,
        bids=[Level(q.price_per_gram, q.amount) for q in first.place if q.side == BUY],
        asks=[Level(q.price_per_gram, q.amount) for q in first.place if q.side == SELL],
    )
    s = snap(book, orders=own)
    again = plan(s, P)
    assert again.place == () and again.cancel == () and len(again.keep) == len(own)
    check_invariants(s, P, again)


def test_unopened_book_gets_no_quotes() -> None:
    assert plan(snap(lot(book_open=False)), P).place == ()


# ---------------------------------------------------------------------------- requoting


def test_small_moves_keep_orders_large_moves_replace_them() -> None:
    first = plan(snap(), P)
    own = as_orders(first)
    # +0.2%: the bids are now a little under their targets, which is fine.
    small = plan(snap(orders=own, feed={(1, 1): REF + REF * 20 // BPS}), P)
    assert small.cancel == () and small.place == () and len(small.keep) == 3
    # -0.2%: the bids would pay more than the targets; they follow the price down at once.
    down = plan(snap(orders=own, feed={(1, 1): REF - REF * 20 // BPS}), P)
    assert len(down.cancel) == 3 and len(down.place) == 3
    # +10%: no old order is near any new level (a shift of one ladder step would keep them).
    big = plan(snap(orders=own, feed={(1, 1): REF + REF // 10}), P)
    assert len(big.cancel) == 3 and len(big.place) == 3 and big.keep == ()


def test_orders_ending_today_are_renewed() -> None:
    first = plan(snap(day=10), P)
    own = as_orders(first)  # valid until day 11
    pl = plan(snap(day=11, orders=own), P)
    assert len(pl.cancel) == 3 and len(pl.place) == 3
    assert all(q.valid_until_day == 12 for q in pl.place)


def test_mostly_filled_orders_are_topped_up() -> None:
    first = plan(snap(), P)
    own = list(as_orders(first))
    own[0] = replace(own[0], remaining=9 * KG)  # 11 of 20 kg filled
    pl = plan(snap(orders=tuple(own)), P)
    assert pl.cancel == (own[0].order_hash,) and len(pl.place) == 1


def test_orders_of_unknown_lots_are_cancelled() -> None:
    stray = OwnOrder("0x" + "ab" * 32, 9, BUY, REF, KG, 11)
    pl = plan(snap(orders=(stray,)), P)
    assert stray.order_hash in pl.cancel


# ---------------------------------------------------------------------------- the lot's last days


def test_stop_buying_then_discount_then_hal() -> None:
    expiry = 20
    s3 = snap(lot(inv=40 * KG, expiry=expiry), day=expiry - 3)
    asks3 = side(plan(s3, P), SELL)
    s2 = snap(lot(inv=40 * KG, expiry=expiry), day=expiry - 2)
    p2 = plan(s2, P)
    assert side(p2, BUY) == []
    assert len(side(plan(snap(lot(inv=40 * KG, expiry=expiry), day=expiry - 4), P), BUY)) == 3
    # 3 days left: 2% lower than the normal asks (4 days left).
    asks4 = side(plan(snap(lot(inv=40 * KG, expiry=expiry), day=expiry - 4), P), SELL)
    assert asks3[0][0] < asks4[0][0]
    assert asks3[0][0] == pytest.approx(24.84)  # 25 * (1 + 1.5% - 0.16% skew - 2%) = 24.835, rounded up


def test_last_day_cancels_first_then_sells_to_the_hal() -> None:
    hal = {(1, 1): product()}
    day = 20
    own = (OwnOrder("0x" + "01" * 32, 1, SELL, REF, 10 * KG, day),)
    first = plan(snap(lot(inv=30 * KG, expiry=day), day=day, hal=hal, orders=own), P)
    assert first.cancel == (own[0].order_hash,) and first.hal_sales == () and first.place == ()
    s = snap(lot(inv=30 * KG, expiry=day), day=day, hal=hal)
    second = plan(s, P)
    assert [(x.lot_id, x.grams) for x in second.hal_sales] == [(1, 30 * KG)]
    sale = second.hal_sales[0]
    assert sale.expected_total == hal_total(product(), 30 * KG, 10**30)
    assert sale.min_price_per_gram == (sale.expected_total // sale.grams) * 9_900 // BPS
    check_invariants(s, P, second)


def test_unsettled_fills_hold_the_exit() -> None:
    s = snap(lot(inv=30 * KG, expiry=10), hal={(1, 1): product()}, pending=(PendingFill(1, SELL, 5 * KG, 0),))
    assert plan(s, P).hal_sales == ()


def test_hal_quota_is_shared_by_lots_of_one_product() -> None:
    hal = {(1, 1): product(limit=100 * KG, bought=60 * KG)}
    s = snap(lot(1, inv=30 * KG, expiry=10), lot(2, inv=30 * KG, expiry=10), hal=hal)
    pl = plan(s, P)
    assert [(x.lot_id, x.grams) for x in pl.hal_sales] == [(1, 30 * KG), (2, 10 * KG)]
    assert any("10000 of 30000" in n for n in pl.notes)
    check_invariants(s, P, pl)


def test_hal_budget_limits_the_exit() -> None:
    hal = {(1, 1): product()}
    s = snap(lot(inv=30 * KG, expiry=10), hal=hal, hal_budget=100 * SIM)
    pl = plan(s, P)
    assert pl.hal_sales and pl.hal_sales[0].expected_total <= 100 * SIM
    assert pl.hal_sales[0].grams < 30 * KG
    check_invariants(s, P, pl)


def test_no_hal_product_means_no_exit() -> None:
    pl = plan(snap(lot(inv=30 * KG, expiry=10)), P)
    assert pl.hal_sales == () and any("does not buy" in n for n in pl.notes)


def test_max_lots_prefers_the_latest_expiry() -> None:
    p = replace(P, max_lots=2)
    s = snap(lot(1, expiry=30), lot(2, expiry=90), lot(3, expiry=60), lot(4, expiry=90))
    bid_lots = sorted({q.lot_id for q in plan(s, p).place if q.side == BUY})
    assert bid_lots == [2, 4]


# ---------------------------------------------------------------------------- parameters


def test_parameter_ranges() -> None:
    for name, (low, high) in RANGES.items():
        with pytest.raises(ValueError, match=name):
            MarketMakerParams(**{name: high + 1})
        if low > 0:
            with pytest.raises(ValueError, match=name):
                MarketMakerParams(**{name: low - 1})
    with pytest.raises(ValueError, match="min_half_spread"):
        MarketMakerParams(half_spread_bps=40, min_half_spread_bps=50)
    with pytest.raises(ValueError, match="unknown"):
        MarketMakerParams.from_mapping({"spread": 1})
    with pytest.raises(ValueError, match="below 100%"):
        MarketMakerParams(half_spread_bps=2_000, skew_max_bps=2_000, level_step_bps=2_000, levels=5)


# ---------------------------------------------------------------------------- properties

ADDR_HASHES = [f"0x{i:064x}" for i in range(1, 40)]


@st.composite
def params(draw: st.DrawFn) -> MarketMakerParams:
    half = draw(st.integers(10, 500))
    return MarketMakerParams(
        half_spread_bps=half,
        min_half_spread_bps=draw(st.integers(0, half)),
        level_step_bps=draw(st.integers(1, 300)),
        levels=draw(st.integers(1, 5)),
        size_g=draw(st.integers(KG, 50 * KG)),
        size_growth_bps=draw(st.integers(10_000, 20_000)),
        skew_max_bps=draw(st.integers(0, 500)),
        inv_cap_lot_g=(cap := draw(st.integers(KG, 300 * KG))),
        inv_cap_total_g=draw(st.integers(cap, 600 * KG)),
        capital_cap_wei=draw(st.integers(SIM, 20_000 * SIM)),
        max_lots=draw(st.integers(1, 4)),
        stop_buy_days=(stop := draw(st.integers(0, 5))),
        exit_days=draw(st.integers(0, 6)),
        exit_discount_bps=draw(st.integers(0, 500)),
        hal_exit_days=draw(st.integers(0, stop)),
        hal_slippage_bps=draw(st.integers(0, 500)),
        requote_bps=draw(st.integers(0, 200)),
        order_life_days=draw(st.integers(1, 3)),
    )


prices = st.integers(1_000, 6_000).map(lambda t: t * PRICE_TICK)  # 10 to 60 SIM/kg


@st.composite
def snapshots(draw: st.DrawFn) -> Snapshot:
    day = draw(st.integers(0, 30))
    n = draw(st.integers(1, 4))
    lots = []
    for lot_id in range(1, n + 1):
        lots.append(
            LotView(
                lot_id=lot_id,
                crop_id=draw(st.integers(1, 2)),
                grade=1,
                expiry_day=day + draw(st.integers(-1, 12)),
                book_open=draw(st.booleans()) or draw(st.booleans()),
                bids=tuple(
                    sorted(
                        {
                            Level(pr, g)
                            for pr, g in draw(
                                st.lists(st.tuples(prices, st.integers(1, 50 * KG)), max_size=3)
                            )
                        },
                        key=lambda lv: -lv.price_per_gram,
                    )
                ),
                asks=tuple(
                    sorted(
                        {
                            Level(pr, g)
                            for pr, g in draw(
                                st.lists(st.tuples(prices, st.integers(1, 50 * KG)), max_size=3)
                            )
                        },
                        key=lambda lv: lv.price_per_gram,
                    )
                ),
                inventory_g=draw(st.integers(0, 400 * KG)),
            )
        )
    hashes = iter(ADDR_HASHES)
    orders = tuple(
        OwnOrder(
            next(hashes),
            draw(st.integers(1, n + 1)),
            draw(st.sampled_from([BUY, SELL])),
            pr,
            g,
            day + draw(st.integers(0, 2)),
        )
        for pr, g in draw(st.lists(st.tuples(prices, st.integers(1, 40 * KG)), max_size=6))
    )
    pending = tuple(
        PendingFill(lot_id, sd, g, g * REF if sd == BUY else 0)
        for lot_id, sd, g in draw(
            st.lists(
                st.tuples(st.integers(1, n), st.sampled_from([BUY, SELL]), st.integers(1, 20 * KG)),
                max_size=3,
            )
        )
    )
    hal: dict[tuple[int, int], HalProduct] = {}
    for crop in (1, 2):
        if draw(st.booleans()):
            limit = draw(st.integers(10 * KG, 500 * KG))
            hal[(crop, 1)] = HalProduct(
                draw(prices), limit, draw(st.integers(0, 10_000)), draw(st.integers(0, limit))
            )
    feed = {(crop, 1): draw(prices) for crop in (1, 2) if draw(st.booleans())}
    return Snapshot(
        day=day,
        fee_bps=draw(st.sampled_from([0, 100, 250])),
        sim_balance=draw(st.integers(0, 30_000 * SIM)),
        sim_allowance=draw(st.sampled_from([UNLIMITED, 0, 5_000 * SIM])),
        hal_budget=draw(st.integers(0, 20_000 * SIM)),
        hal=hal,
        lots=tuple(lots),
        orders=orders,
        pending=pending,
        feed=feed,
    )


@settings(max_examples=600, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(snapshots(), params())
def test_invariants_hold_on_random_snapshots(s: Snapshot, p: MarketMakerParams) -> None:
    pl = plan(s, p)
    check_invariants(s, p, pl)
    assert plan(s, p) == pl  # deterministic


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(snapshots(), params())
def test_the_next_round_keeps_what_it_placed(s: Snapshot, p: MarketMakerParams) -> None:
    """Nothing changes but the plan was carried out: the second round places nothing new on the
    lots it quoted and cancels none of its own fresh orders."""
    first = plan(s, p)
    if first.hal_sales:
        return  # selling to the Hal changes the inventory
    placed = as_orders(first, start=1_000)
    kept = tuple(o for o in s.orders if o.order_hash in first.keep)
    own = kept + placed
    after = replace(s, orders=own, lots=tuple(with_own_orders(lv, s.orders, own) for lv in s.lots))
    second = plan(after, p)
    check_invariants(after, p, second)
    fresh = {o.order_hash for o in placed}
    assert not fresh & set(second.cancel), second.notes


def test_kept_quotes_are_never_more_aggressive_than_their_targets() -> None:
    # A tight market (0.1% either side): a bid kept above its target and an ask kept below it
    # could cross. Such orders are replaced; less aggressive ones within 0.5% stay.
    p = replace(P, half_spread_bps=10, min_half_spread_bps=0, levels=1, requote_bps=50)
    first = plan(snap(lot(inv=40 * KG)), p)
    bid = next(q for q in first.place if q.side == BUY)
    ask = next(q for q in first.place if q.side == SELL)
    eager = (
        OwnOrder("0x" + "0b" * 32, 1, BUY, floor_tick(bid.price_per_gram * 10_040 // BPS), bid.amount, 11),
        OwnOrder("0x" + "0a" * 32, 1, SELL, ceil_tick(ask.price_per_gram * 9_960 // BPS), ask.amount, 11),
    )
    assert eager[0].price_per_gram >= eager[1].price_per_gram
    s = snap(lot(inv=40 * KG), orders=eager)
    pl = plan(s, p)
    assert set(pl.cancel) == {o.order_hash for o in eager} and len(pl.place) == 2
    check_invariants(s, p, pl)
    patient = (
        OwnOrder("0x" + "0d" * 32, 1, BUY, floor_tick(bid.price_per_gram * 9_960 // BPS), bid.amount, 11),
        OwnOrder("0x" + "0c" * 32, 1, SELL, ceil_tick(ask.price_per_gram * 10_040 // BPS), ask.amount, 11),
    )
    s = snap(lot(inv=40 * KG), orders=patient)
    pl = plan(s, p)
    assert set(pl.keep) == {o.order_hash for o in patient} and pl.place == ()
    check_invariants(s, p, pl)
