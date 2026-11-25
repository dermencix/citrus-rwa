"""Trader bots (M7.6.2): each strategy on hand-built markets, the shared limits, and the invariants
on random markets (Hypothesis)."""

from dataclasses import replace
from typing import Any

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from citrus.bots.common import (
    BPS,
    AccountView,
    HalProduct,
    Level,
    LotMarket,
    MarketView,
    OwnOrder,
    PendingFill,
    hal_floor,
    hal_total,
    others,
)
from citrus.bots.exit import may_buy, may_sell
from citrus.bots.traders import make_trader
from citrus.bots.traders.arbitrage import profitable_grams
from citrus.bots.traders.base import KG, SIM, Trader
from citrus.exchange.checks import buy_cost
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, PRICE_TICK, SELL
from citrus.indexer.handlers.sim import UNLIMITED

REF = 25 * SIM // KG  # 25 SIM/kg
ME = "0x" + "77" * 20
ALWAYS = {"participation_bps": BPS, "cancel_bps": 0}


def kg(price_per_gram: int) -> float:
    return price_per_gram * KG / SIM


def lot(
    lot_id: int = 1,
    *,
    crop: int = 1,
    expiry: int = 60,
    bids: tuple[tuple[float, int], ...] = (),
    asks: tuple[tuple[float, int], ...] = (),
    trades: tuple[int, ...] = (),
) -> LotMarket:
    """Prices in SIM/kg."""

    def lv(levels: tuple[tuple[float, int], ...]) -> tuple[Level, ...]:
        return tuple(Level(round(p * 100) * PRICE_TICK, g) for p, g in levels)

    return LotMarket(lot_id, crop, 1, expiry, True, lv(bids), lv(asks), trades)


CHEAP = LotMarket(1, 1, 1, 60, True, (Level(2_100 * PRICE_TICK, KG),), (Level(2_200 * PRICE_TICK, 50 * KG),))


def market(
    *lots: LotMarket,
    day: int = 10,
    hal: dict[tuple[int, int], HalProduct] | None = None,
    feed: dict[tuple[int, int], int] | None = None,
    history: dict[tuple[int, int], tuple[tuple[int, int], ...]] | None = None,
    forecast: dict[tuple[int, int], int] | None = None,
    hal_budget: int = 10**6 * SIM,
) -> MarketView:
    return MarketView(
        day=day,
        fee_bps=100,
        hal_budget=hal_budget,
        hal=hal or {},
        lots=lots or (lot(),),
        feed={(1, 1): REF} if feed is None else feed,
        history=history or {},
        forecast_bps=forecast or {},
    )


def account(
    *,
    held: dict[int, int] | None = None,
    orders: tuple[OwnOrder, ...] = (),
    pending: tuple[PendingFill, ...] = (),
    sim: int = 100_000 * SIM,
    cost: dict[int, int] | None = None,
) -> AccountView:
    return AccountView(ME, sim, UNLIMITED, held or {}, orders, pending, cost or {})


def trader(
    kind: str,
    preset: str | None = None,
    *,
    seed: int = 1,
    limits: dict[str, Any] | None = None,
    **params: Any,
) -> Trader:
    return make_trader(kind, preset=preset, limits={**ALWAYS, **(limits or {})}, params=params, seed=seed)


def hal(
    ref: int = REF, *, limit: int = 1_000 * KG, slope: int = 4_000, bought: int = 0
) -> dict[tuple[int, int], HalProduct]:
    return {(1, 1): HalProduct(ref, limit, slope, bought)}


# ---------------------------------------------------------------------------- the heterogeneous trader


def test_fundamentalist_buys_cheap_asks_and_sells_into_rich_bids() -> None:
    t = trader("trader", "fundamentalist")
    cheap = market(lot(asks=((22.0, 50 * KG),), bids=((21.0, 10 * KG),)))
    d = t.decide(cheap, account())
    (q,) = d.actions.place
    assert (q.side, q.post_only, q.amount <= 20 * KG) == (BUY, False, True)
    assert kg(q.price_per_gram) >= 22.0  # takes the ask
    rich = market(lot(bids=((28.0, 50 * KG),), asks=((29.0, 10 * KG),)))
    d = t.decide(rich, account(held={1: 30 * KG}))
    (q,) = d.actions.place
    assert (q.side, q.post_only) == (SELL, False) and kg(q.price_per_gram) <= 28.0


def test_fundamentalist_stays_out_of_a_fair_market() -> None:
    t = trader("trader", "fundamentalist")
    fair = market(lot(bids=((24.9, 10 * KG),), asks=((25.1, 10 * KG),)))
    assert all(t.decide(fair, account(held={1: 10 * KG})).actions.place == () for _ in range(50))


def test_chartist_follows_the_trend() -> None:
    up = {(1, 1): ((6, REF * 90 // 100), (8, REF * 95 // 100), (10, REF))}
    down = {(1, 1): ((6, REF * 110 // 100), (8, REF * 105 // 100), (10, REF))}
    book = lot(bids=((24.9, 10 * KG),), asks=((25.1, 50 * KG),))
    t = trader("trader", "chartist")
    assert [q.side for q in t.decide(market(book, history=up), account()).actions.place] == [BUY]
    t = trader("trader", "chartist")
    sides = [q.side for q in t.decide(market(book, history=down), account(held={1: 30 * KG})).actions.place]
    assert sides == [SELL]


def test_informed_trader_acts_on_the_forecast_and_falls_back_without_one() -> None:
    book = lot(bids=((24.9, 10 * KG),), asks=((25.1, 50 * KG),))
    t = trader("trader", "informed")
    assert [q.side for q in t.decide(market(book, forecast={(1, 1): 1_000}), account()).actions.place] == [
        BUY
    ]
    t = trader("trader", "informed")
    assert all(t.decide(market(book), account()).actions.place == () for _ in range(30))


def test_expectation_is_the_wish_without_the_noise() -> None:
    """M8.6: the terminal shows `expectation`; with no noise and no margin the trader's limit is the
    mid moved by exactly that signal."""
    import math

    from citrus.bots.traders.heterogeneous import PRESETS, expectation

    book = lot(bids=((24.0, 10 * KG),), asks=((24.4, 50 * KG),), trades=(24 * SIM // KG, 24 * SIM // KG))
    up = {(1, 1): ((6, REF * 90 // 100), (8, REF * 95 // 100), (10, REF))}
    m = market(book, history=up, forecast={(1, 1): 500})
    for preset in ("fundamentalist", "chartist", "informed"):
        view = replace(PRESETS[preset], w_noise=1, sigma_bps=0, k_max_bps=0, max_buy_bps=30_000)
        e = expectation(view, m, book)
        assert e.mid == (book.bids[0].price_per_gram + book.asks[0].price_per_gram) // 2
        assert e.anchor == REF and e.signal > 0, (preset, e)
        t = trader("trader", preset, w_noise=1, sigma_bps=0, k_max_bps=0, max_buy_bps=30_000)
        (w,) = t.wishes(m, account())
        assert (w.side, w.limit_price) == (BUY, int(e.mid * math.exp(e.signal))), preset
    # By hand: the fundamentalist's term is w_f·(F − p)/p, the informed one's F is the forecast.
    f = expectation(PRESETS["fundamentalist"], m, book)
    assert f.fundamental_term == BPS * (REF - f.mid) / f.mid and f.chartist_term == 0
    assert expectation(PRESETS["informed"], m, book).fundamental == REF * 10_500 // BPS
    c = expectation(PRESETS["chartist"], m, book)
    # The last 4 days of the reference (days 8 and 10), averaged with the flat trades (0).
    assert c.trend_per_day == math.log(REF / (REF * 95 // 100)) / 2 / 2
    assert c.chartist_term == BPS * c.trend_per_day * 5


def test_zi_c_never_buys_above_value_nor_sells_below_cost() -> None:
    # A wide noise trader whose value is the reference and whose cost is 95% of it.
    for seed in range(300):
        t = trader(
            "trader", "noise", seed=seed, sigma_bps=3_000, k_max_bps=0, max_buy_bps=BPS, min_sell_bps=9_500
        )
        d = t.decide(
            market(lot(bids=((20.0, 99 * KG),), asks=((30.0, 99 * KG),))), account(held={1: 99 * KG})
        )
        for q in d.actions.place:
            if q.side == BUY:
                assert q.price_per_gram <= REF
            else:
                assert q.price_per_gram >= REF * 95 // 100


def test_zi_u_is_not_bound_by_value() -> None:
    above = 0
    for seed in range(300):
        t = trader("trader", "noise", seed=seed, sigma_bps=3_000, k_max_bps=0, max_buy_bps=BPS, constrained=0)
        d = t.decide(market(lot(asks=((40.0, 99 * KG),))), account())
        above += sum(1 for q in d.actions.place if q.side == BUY and q.price_per_gram > REF)
    assert above > 0


# ---------------------------------------------------------------------------- the consumer


def test_consumer_takes_asks_up_to_its_willingness_and_the_day_s_need() -> None:
    t = trader("consumer", daily_demand_g=30 * KG, demand_var_bps=0, wtp_min_bps=11_000, wtp_max_bps=11_000)
    d = t.decide(market(lot(asks=((26.0, 100 * KG),))), account())
    (q,) = d.actions.place
    assert (q.side, q.post_only, q.amount) == (BUY, False, 30 * KG)
    assert kg(q.price_per_gram) == 27.5  # R = 25 * 1.10
    assert d.actions.hal_sales == ()


def test_consumer_rests_a_patient_bid_when_asks_are_dear() -> None:
    t = trader("consumer", demand_var_bps=0, wtp_min_bps=10_000, wtp_max_bps=10_000)
    d = t.decide(market(lot(asks=((26.0, 100 * KG),))), account())
    (q,) = d.actions.place
    assert (q.side, q.post_only, kg(q.price_per_gram)) == (BUY, True, 24.25)  # 97% of 25


def test_consumer_prefers_fresh_produce() -> None:
    # Same price; lot 2 has 2 days left (5 under the 7-day freshness: R 7.5% lower).
    t = trader("consumer", demand_var_bps=0, wtp_min_bps=10_500, wtp_max_bps=10_500)
    m = market(lot(1, expiry=40, asks=((25.0, 100 * KG),)), lot(2, expiry=12, asks=((24.9, 100 * KG),)))
    assert [q.lot_id for q in t.decide(m, account()).actions.place] == [1]


def test_consumer_need_falls_as_it_buys_and_resets_each_day() -> None:
    t = trader("consumer", daily_demand_g=30 * KG, demand_var_bps=0, wtp_min_bps=11_000, wtp_max_bps=11_000)
    m = market(lot(asks=((26.0, 100 * KG),)))
    assert t.decide(m, account()).actions.place[0].amount == 30 * KG
    # 20 kg arrived (pending), 10 kg still wanted.
    got = account(pending=(PendingFill(1, BUY, 20 * KG, 20 * KG * REF),))
    assert t.decide(m, got).actions.place[0].amount == 10 * KG
    assert t.decide(m, account(held={1: 30 * KG})).actions.place == ()
    assert t.decide(replace(m, day=11), account(held={1: 30 * KG})).actions.place[0].amount == 30 * KG


def test_consumer_never_sells_or_goes_to_the_hal() -> None:
    t = trader("consumer")
    m = market(lot(expiry=10, bids=((40.0, 99 * KG),)), hal=hal())
    d = t.decide(m, account(held={1: 99 * KG}))
    assert all(q.side == BUY for q in d.actions.place) and d.actions.hal_sales == ()


# ---------------------------------------------------------------------------- the arbitrageur


def test_profitable_grams_takes_only_slices_that_pay() -> None:
    product = HalProduct(REF, 1_000 * KG, 4_000, 0)
    cheap, dearer = 2_250 * PRICE_TICK, 2_350 * PRICE_TICK  # 22.50 and 23.50 SIM/kg
    grams, worst, cost = profitable_grams(
        product, [(cheap, 50 * KG), (dearer, 500 * KG)], 100, 10**30, 100, 10**9
    )
    assert grams > 50 * KG and worst == dearer  # part of the 23.50 level still pays
    total = hal_total(product, grams, 10**30)
    assert total is not None and total * (BPS - 100) >= cost * BPS

    # The last gram taken pays; the next one would not.
    def extra(g: int) -> int:
        before, after = hal_total(product, g - 1, 10**30), hal_total(product, g, 10**30)
        assert before is not None and after is not None
        return after - before

    assert extra(grams) * (BPS - 100) >= dearer * (BPS + 100)
    assert extra(grams + 1) * (BPS - 100) < dearer * (BPS + 100)
    # A level over the Hal's price is never touched, however cheap the levels before it.
    grams, worst, _ = profitable_grams(
        product, [(cheap, 50 * KG), (3_000 * PRICE_TICK, 500 * KG)], 100, 10**30, 100, 10**9
    )
    assert (grams, worst) == (50 * KG, cheap)


def test_arbitrageur_buys_under_the_hal_and_sells_to_it() -> None:
    t = trader("arbitrage")
    m = market(lot(asks=((22.0, 40 * KG), (30.0, 40 * KG))), hal=hal(), feed={})
    (q,) = t.decide(m, account()).actions.place
    assert (q.side, q.post_only, q.amount, kg(q.price_per_gram)) == (BUY, False, 40 * KG, 22.0)
    d = t.decide(replace(m, lots=(lot(),)), account(held={1: 40 * KG}))
    assert [(s.lot_id, s.grams) for s in d.actions.hal_sales] == [(1, 40 * KG)]


def test_arbitrageur_ignores_fair_asks_and_counts_its_waiting_stock() -> None:
    t = trader("arbitrage")
    assert t.decide(market(lot(asks=((25.0, 40 * KG),)), hal=hal(), feed={}), account()).actions.place == ()
    # The Hal has 50 kg of room left; 50 kg already waits to be sold to it (unsettled).
    m = market(lot(asks=((22.0, 40 * KG),)), hal=hal(limit=100 * KG, bought=50 * KG), feed={})
    waiting = account(pending=(PendingFill(1, BUY, 50 * KG, 50 * KG * REF),))
    assert t.decide(m, waiting).actions.place == ()


# ---------------------------------------------------------------------------- the shared limits


def test_capital_is_the_api_rule() -> None:
    # Orders up to a tonne: the 300 SIM capital binds (at the limit price, as the API counts it).
    t = trader("trader", "fundamentalist", limits={"capital_wei": 300 * SIM, "max_order_g": 1_000 * KG})
    (q,) = t.decide(market(CHEAP), account()).actions.place
    assert buy_cost(q.price_per_gram * q.amount, 100) <= 300 * SIM
    assert buy_cost(q.price_per_gram * (q.amount + 1), 100) > 300 * SIM


def test_open_buys_and_unsettled_buys_count() -> None:
    t = trader("trader", "fundamentalist", limits={"capital_wei": 300 * SIM})
    busy = account(
        orders=(OwnOrder("0x01", 1, BUY, 2_000 * PRICE_TICK, 10 * KG, 11),),
        pending=(PendingFill(1, BUY, 2 * KG, 2 * KG * REF),),
    )
    d = t.decide(market(CHEAP), busy)
    open_notional = 2_000 * PRICE_TICK * 10 * KG
    for q in d.actions.place:
        assert buy_cost(open_notional + q.price_per_gram * q.amount, 100) + 2 * KG * REF <= 300 * SIM


def test_position_caps_and_day_caps() -> None:
    t = trader(
        "trader", "fundamentalist", limits={"max_position_lot_g": 25 * KG, "max_position_total_g": 25 * KG}
    )
    (q,) = t.decide(market(CHEAP), account(held={1: 20 * KG})).actions.place
    assert q.amount == 5 * KG
    t = trader("trader", "fundamentalist", limits={"max_orders_per_day": 1})
    m = market(lot(bids=((21.0, 1 * KG),), asks=((22.0, 500 * KG),)))
    assert len(t.decide(m, account()).actions.place) == 1
    assert t.decide(m, account()).actions.place == ()
    assert len(t.decide(replace(m, day=11), account()).actions.place) == 1


def test_stop_loss_allows_only_sales() -> None:
    t = trader("trader", "fundamentalist")
    m = market(CHEAP)
    lossy = account(held={1: 10 * KG}, cost={1: REF * 13 // 10})  # paid 32.5, marked at 25
    assert t.decide(m, lossy).actions.place == ()
    assert len(t.decide(m, account(held={1: 10 * KG}, cost={1: REF})).actions.place) == 1


def test_sales_are_never_cheaper_than_the_hal() -> None:
    t = trader("trader", "noise", sigma_bps=3_000)
    m = market(lot(bids=((10.0, 99 * KG),)), hal=hal(), feed={})
    for _ in range(200):
        for q in t.decide(m, account(held={1: 99 * KG})).actions.place:
            if q.side == SELL:
                assert q.price_per_gram >= hal_floor(hal()[(1, 1)], q.amount, 10**6 * SIM)


def test_the_last_days() -> None:
    t = trader("trader", "fundamentalist")
    near = market(
        lot(expiry=13, bids=((21.0, 1 * KG),), asks=((22.0, 50 * KG),))
    )  # 3 days left = stop_buy_days
    assert t.decide(near, account()).actions.place == ()
    own = (OwnOrder("0x02", 1, SELL, 3_000 * PRICE_TICK, 5 * KG, 10),)
    last = market(lot(expiry=10, bids=((30.0, 50 * KG),)), hal=hal(), feed={})
    first = t.decide(last, account(held={1: 10 * KG}, orders=own))
    assert first.actions.cancel == ("0x02",) and first.actions.place == () and first.actions.hal_sales == ()
    second = t.decide(last, account(held={1: 10 * KG}))
    assert [(s.lot_id, s.grams) for s in second.actions.hal_sales] == [(1, 10 * KG)]


def test_a_buy_never_meets_the_bot_s_own_sell() -> None:
    t = trader("trader", "fundamentalist")
    own = (OwnOrder("0x03", 1, SELL, 2_150 * PRICE_TICK, 5 * KG, 11),)
    assert (
        t.decide(
            market(lot(bids=((21.0, 1 * KG),), asks=((21.5, 5 * KG), (22.0, 50 * KG)))),
            account(orders=own, held={1: 5 * KG}),
        ).actions.place
        == ()
    )


# ---------------------------------------------------------------------------- properties

prices = st.integers(1_500, 3_500).map(lambda t: t * PRICE_TICK)
KINDS = [
    ("trader", "noise"),
    ("trader", "fundamentalist"),
    ("trader", "chartist"),
    ("trader", "informed"),
    ("consumer", None),
    ("arbitrage", None),
]


@st.composite
def worlds(draw: st.DrawFn) -> tuple[MarketView, AccountView]:
    day = draw(st.integers(0, 20))
    lots = []
    for lot_id in range(1, draw(st.integers(1, 3)) + 1):
        bids = sorted(
            {(draw(prices), draw(st.integers(1, 80 * KG))) for _ in range(draw(st.integers(0, 3)))},
            reverse=True,
        )
        asks = sorted({(draw(prices), draw(st.integers(1, 80 * KG))) for _ in range(draw(st.integers(0, 3)))})
        lots.append(
            LotMarket(
                lot_id,
                draw(st.integers(1, 2)),
                1,
                day + draw(st.integers(-1, 15)),
                draw(st.booleans()) or draw(st.booleans()),
                tuple(Level(p, g) for p, g in bids),
                tuple(Level(p, g) for p, g in asks),
                tuple(draw(st.lists(prices, max_size=4))),
            )
        )
    hal_map = {
        (c, 1): HalProduct(
            draw(prices),
            (lim := draw(st.integers(10 * KG, 500 * KG))),
            draw(st.integers(0, BPS)),
            draw(st.integers(0, lim)),
        )
        for c in (1, 2)
        if draw(st.booleans())
    }
    m = MarketView(
        day=day,
        fee_bps=draw(st.sampled_from([0, 100])),
        hal_budget=draw(st.integers(0, 50_000 * SIM)),
        hal=hal_map,
        lots=tuple(lots),
        feed={(c, 1): draw(prices) for c in (1, 2) if draw(st.booleans())},
        history={(1, 1): ((day - 4, draw(prices)), (day, draw(prices)))} if draw(st.booleans()) else {},
        forecast_bps={(1, 1): draw(st.integers(-2_000, 2_000))} if draw(st.booleans()) else {},
    )
    held = {lv.lot_id: draw(st.integers(0, 100 * KG)) for lv in lots if draw(st.booleans())}
    orders = tuple(
        OwnOrder(
            f"0x{i:02x}",
            draw(st.integers(1, len(lots))),
            draw(st.sampled_from([BUY, SELL])),
            draw(prices),
            draw(st.integers(KG, 30 * KG)),
            day + 1,
        )
        for i in range(draw(st.integers(0, 3)))
    )
    pending = tuple(
        PendingFill(draw(st.integers(1, len(lots))), s, g, g * REF if s == BUY else 0)
        for s, g in draw(
            st.lists(st.tuples(st.sampled_from([BUY, SELL]), st.integers(1, 10 * KG)), max_size=2)
        )
    )
    a = AccountView(
        ME,
        draw(st.integers(0, 20_000 * SIM)),
        draw(st.sampled_from([UNLIMITED, 3_000 * SIM])),
        held,
        orders,
        pending,
        {},
    )
    return m, a


def check_invariants(t: Trader, m: MarketView, a: AccountView, decision: Any) -> None:
    p = t.base
    lots = {lv.lot_id: lv for lv in m.lots}
    act = decision.actions
    assert len(set(act.cancel)) == len(act.cancel) and set(act.cancel) <= {o.order_hash for o in a.orders}
    cancelled = set(act.cancel)
    still_open = [o for o in a.orders if o.order_hash not in cancelled]
    notional = sum(o.price_per_gram * o.remaining for o in still_open if o.side == BUY)
    budget = min(p.capital_wei, a.sim_balance, a.sim_allowance)
    for q in act.place:
        lv = lots[q.lot_id]
        days_left = lv.expiry_day - m.day
        assert q.price_per_gram > 0 and q.price_per_gram % PRICE_TICK == 0
        assert MIN_ORDER_GRAMS <= q.amount <= p.max_order_g
        assert m.day <= q.valid_until_day <= lv.expiry_day
        assert lv.book_open
        if q.side == BUY:
            assert may_buy(days_left, p.stop_buy_days, p.hal_exit_days)
            notional += q.price_per_gram * q.amount
            asks = others(lv.asks, a.orders, SELL)
            if q.post_only:
                assert not asks or q.price_per_gram < asks[0].price_per_gram
        else:
            assert may_sell(days_left, p.hal_exit_days)
            product = m.hal.get((lv.crop_id, lv.grade))
            assert q.price_per_gram >= hal_floor(product, q.amount, m.hal_budget)
    if any(q.side == BUY for q in act.place):
        assert buy_cost(notional, m.fee_bps) + a.pending_cost() <= budget, "capital"
    for lot_id in lots:
        sells = sum(q.amount for q in act.place if q.side == SELL and q.lot_id == lot_id)
        open_sells = sum(o.remaining for o in still_open if o.side == SELL and o.lot_id == lot_id)
        if sells:
            assert sells + open_sells <= a.held(lot_id) - a.pending_grams(lot_id, SELL), "short sale"
    assert len(act.place) <= p.max_orders_per_day
    for sale in act.hal_sales:
        assert a.held(sale.lot_id) >= sale.grams > 0
        assert not any(o.lot_id == sale.lot_id for o in a.orders)


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(worlds(), st.sampled_from(KINDS), st.integers(0, 2**32))
def test_invariants_hold_for_every_trader(
    world: tuple[MarketView, AccountView], kind: tuple[str, str | None], seed: int
) -> None:
    m, a = world
    t = trader(kind[0], kind[1], seed=seed)
    d = t.decide(m, a)
    check_invariants(t, m, a, d)
    again = trader(kind[0], kind[1], seed=seed).decide(m, a)
    assert again == d  # the same seed, market and account give the same decision


class _Taker(Trader):
    """Wants to sell 9 kg into the bids at a limit under the Hal floor."""

    def wishes(self, market: MarketView, account: AccountView) -> list[Any]:
        from citrus.bots.traders.base import Wish

        return [Wish(3, SELL, 1_950 * PRICE_TICK, 9 * KG, True, "take")]


def test_a_taking_sell_meets_the_hal_floor_of_the_smaller_amount_it_takes() -> None:
    """Found by the M7.6.4 stress set: the floor was checked for the wished grams, then the order
    shrank to the 2.2 kg the bid held, for which the Hal pays more a gram."""
    hal = {(1, 1): HalProduct(2_582 * PRICE_TICK, 400 * KG, 4_000, 240 * KG)}
    budget = 394_868 * SIM
    book = LotMarket(3, 1, 1, 64, True, (Level(1_979 * PRICE_TICK, 2_200),), ())
    m = MarketView(55, 100, budget, hal, (book,), feed={(1, 1): 2_582 * PRICE_TICK})
    a = AccountView(ME, 0, UNLIMITED, {3: 9_083}, (), ())
    t = _Taker(replace(make_trader("trader", preset="noise", limits={}, params={}, seed=1).base, **ALWAYS), 1)
    floor_wished, floor_taken = hal_floor(hal[(1, 1)], 9 * KG, budget), hal_floor(hal[(1, 1)], 2_200, budget)
    assert floor_wished < 1_979 * PRICE_TICK and floor_wished < floor_taken
    d = t.decide(m, a)
    for q in d.actions.place:
        assert q.price_per_gram >= hal_floor(hal[(1, 1)], q.amount, budget)
    check_invariants(t, m, a, d)
