"""The holder seller and the sandbox's operator outage (M7.6.4)."""

from citrus.bots.common import (
    AccountView,
    HalProduct,
    Level,
    LotMarket,
    MarketView,
    OwnOrder,
    hal_floor,
    hal_total,
)
from citrus.bots.sandbox import KG, SIM, BotEntry, LotSpec, PricePath, Sandbox, SandboxConfig
from citrus.bots.traders import make_trader
from citrus.bots.traders.holder import last_call, offer_price
from citrus.exchange.metrics import quality
from citrus.exchange.order import BUY, PRICE_TICK, SELL
from citrus.indexer.handlers.sim import UNLIMITED

REF = 25 * SIM // KG
ME = "0x" + "44" * 20


def market(*, day: int = 10, hal: bool = False, bids: tuple[Level, ...] = ()) -> MarketView:
    lot = LotMarket(1, 1, 1, 40, True, bids, ())
    products = {(1, 1): HalProduct(REF, 1_000 * KG, 4_000, 0)} if hal else {}
    return MarketView(day, 100, 10**6 * SIM, products, (lot,), feed={(1, 1): REF})


def account(held: int, orders: tuple[OwnOrder, ...] = ()) -> AccountView:
    return AccountView(ME, 0, UNLIMITED, {1: held} if held else {}, orders, ())


def test_offer_price_is_the_reference_plus_markup_but_never_under_the_hal() -> None:
    m = market()
    assert offer_price(m, m.lots[0], 10 * KG, 300) == 2575 * PRICE_TICK  # 25.75
    cheap_ref = market(hal=True)
    floor = hal_floor(cheap_ref.hal[(1, 1)], 10 * KG, cheap_ref.hal_budget)
    assert offer_price(cheap_ref, cheap_ref.lots[0], 10 * KG, 0) >= floor


def test_a_holder_offers_once_then_goes_to_the_hal() -> None:
    t = make_trader("holder", preset=None, limits={}, params={"markup_bps": 300, "offer_days": 3}, seed=1)
    m = market(hal=True)
    first = t.decide(m, account(40 * KG))
    (q,) = first.actions.place
    assert (q.side, q.amount, q.post_only, q.valid_until_day) == (SELL, 40 * KG, True, 13)
    assert first.actions.hal_sales == ()
    resting = (OwnOrder("0x1", 1, SELL, q.price_per_gram, 40 * KG, 13),)
    assert (
        t.decide(market(day=11, hal=True), account(40 * KG, resting)).actions.place == ()
    )  # no second offer
    # Three days on, the offer has lapsed (the engine expired it): the rest goes to the Hal.
    late = t.decide(market(day=13, hal=True), account(25 * KG))
    assert [(s.lot_id, s.grams) for s in late.actions.hal_sales] == [(1, 25 * KG)]
    assert late.actions.place == ()


def test_a_holder_takes_a_bid_that_pays_its_price_and_never_buys() -> None:
    t = make_trader("holder", preset=None, limits={}, params={"markup_bps": 300}, seed=1)
    m = market(bids=(Level(2700 * PRICE_TICK, 100 * KG),))
    (q,) = t.decide(m, account(40 * KG)).actions.place
    assert (q.side, q.post_only, q.amount) == (SELL, False, 40 * KG)  # 27.00 bid >= 25.75 ask: it sells
    assert all(q.side == SELL for _ in range(3) for q in t.decide(m, account(0)).actions.place)
    assert all(q.side != BUY for q in t.decide(m, account(0)).actions.place)


def test_operator_outage_holds_settlement_then_clears_the_queue() -> None:
    config = SandboxConfig(
        days=4,
        lots=(LotSpec(1, 1, 1, 0, 30, {"seller": 100 * KG}),),
        prices={(1, 1): PricePath(REF)},
        rounds_per_day=4,
        operator_outages=((1, 2),),  # days 1 and 2
    )
    sb = Sandbox(config, [], seed=0)
    sb.fund("buyer", 10_000 * SIM)
    sb.advance_day()  # day 1: the operator is down
    sb.place("seller", 1, SELL, 2500 * PRICE_TICK, 5 * KG, 9, True)
    sb.place("buyer", 1, BUY, 2500 * PRICE_TICK, 5 * KG, 9, False)
    for _ in range(4):
        sb.run_round()
    assert sb.fills[0].status == "matched" and sb.operator_down()
    # Unsettled, the buyer's 126 SIM still count: 410 kg at 24 (9,938 SIM with the fee) no longer fits.
    assert sb.place("buyer", 1, BUY, 2400 * PRICE_TICK, 410 * KG, 9, True) == "!insufficient_sim"
    sb.advance_day()
    sb.advance_day()  # day 3: back
    sb.run_round()
    assert sb.fills[0].status == "settled"
    latency = quality(sb.tape_now()).latency["match_to_settled"]
    assert latency["max"] is not None and latency["max"] > 4  # longer than a whole day of rounds


def test_holders_give_the_market_maker_stock_in_the_sandbox() -> None:
    from citrus.bots.fleet import BotSpec, make_strategy

    mm = make_strategy(BotSpec("mm", "market_maker", 19, 0, 0))
    holders = [
        BotEntry(
            f"h{i}", make_trader("holder", preset=None, limits={}, params={"markup_bps": 200}, seed=i), 0
        )
        for i in range(3)
    ]
    consumer = BotEntry(
        "c", make_trader("consumer", preset=None, limits={}, params={}, seed=9), 50_000 * SIM, consumes=True
    )
    config = SandboxConfig(
        days=8,
        lots=(LotSpec(1, 1, 1, 0, 60, {f"h{i}": 80 * KG for i in range(3)}),),
        prices={(1, 1): PricePath(REF)},
    )
    sb = Sandbox(config, [BotEntry("mm", mm, 100_000 * SIM), *holders, consumer], seed=1)
    result = sb.run()
    sellers = {f.seller for f in result.fills if f.status == "settled"}
    assert sellers & {"h0", "h1", "h2"} and result.busted == 0 and result.rejections == []


def test_last_call_takes_the_bids_at_or_over_the_hal_price() -> None:
    m = market(hal=True)
    product = m.hal[(1, 1)]
    over = REF + 50 * PRICE_TICK
    under = hal_floor(product, 50 * KG, m.hal_budget) - PRICE_TICK  # under the Hal even for 50 kg
    lot = LotMarket(1, 1, 1, 40, True, (Level(over, 30 * KG), Level(under, 100 * KG)), ())
    call = last_call(m, lot, 50 * KG)
    assert call is not None
    price, grams = call
    assert grams == 30 * KG  # only the bid that beats the Hal
    assert hal_floor(product, 30 * KG, m.hal_budget, m.fee_bps) <= price <= over
    # Nothing over the Hal's price, or no Hal price at all: no last call.
    assert last_call(m, LotMarket(1, 1, 1, 40, True, (Level(under, 100 * KG),), ()), 50 * KG) is None
    no_hal = market(bids=(Level(over, 30 * KG),))
    assert last_call(no_hal, no_hal.lots[0], 50 * KG) is None


def test_a_lapsed_offer_has_a_last_call_then_goes_to_the_hal() -> None:
    t = make_trader("holder", preset=None, limits={}, params={"offer_days": 3}, seed=1)
    t.decide(market(hal=True), account(40 * KG))  # day 10: the offer, valid until day 13
    # 25.50 SIM/kg: over the Hal's 24.95 for 10 kg even after the 1% taker fee (M7 review P3).
    bids = (Level(REF + 50 * PRICE_TICK, 10 * KG),)
    call = t.decide(market(day=13, hal=True, bids=bids), account(25 * KG))
    (q,) = call.actions.place
    assert (q.side, q.amount, q.post_only, q.valid_until_day) == (SELL, 10 * KG, False, 13)
    assert call.actions.hal_sales == ()  # not while the last call is in the book
    # The next round: once only; what the bid did not take goes to the Hal.
    after = t.decide(market(day=13, hal=True), account(15 * KG))
    assert after.actions.place == ()
    assert [(s.lot_id, s.grams) for s in after.actions.hal_sales] == [(1, 15 * KG)]


def test_without_the_last_call_a_lapsed_offer_goes_straight_to_the_hal() -> None:
    t = make_trader("holder", preset=None, limits={}, params={"offer_days": 3, "last_call": False}, seed=1)
    t.decide(market(hal=True), account(40 * KG))
    bids = (Level(REF + 10 * PRICE_TICK, 10 * KG),)
    late = t.decide(market(day=13, hal=True, bids=bids), account(25 * KG))
    assert late.actions.place == ()
    assert [(s.lot_id, s.grams) for s in late.actions.hal_sales] == [(1, 25 * KG)]


def test_the_last_call_compares_with_the_hal_after_the_taker_fee() -> None:
    """M7 review P3: the last call takes bids and pays the 1% taker fee out of its proceeds. A bid
    one tick over the Hal's average (what the market maker quotes) pays the holder less than the Hal
    would: no last call there. Its limit is the price whose proceeds after the fee match the Hal."""
    m = market(hal=True)  # fee 100 bps
    product = m.hal[(1, 1)]
    grams = 30 * KG
    hal = hal_total(product, grams, m.hal_budget)
    assert hal == 2485 * PRICE_TICK * grams  # 25 x (1 - 0.4 x 30/1000 / 2) = 24.85 SIM/kg
    gross = hal_floor(product, grams, m.hal_budget)
    net = hal_floor(product, grams, m.hal_budget, m.fee_bps)
    assert gross < net
    one_tick_over = LotMarket(1, 1, 1, 40, True, (Level(gross + PRICE_TICK, grams),), ())
    assert last_call(m, one_tick_over, grams) is None
    proceeds = (gross + PRICE_TICK) * grams
    assert proceeds - proceeds * m.fee_bps // 10_000 < hal  # it would have paid less than the Hal
    at_net = LotMarket(1, 1, 1, 40, True, (Level(net, grams),), ())
    assert last_call(m, at_net, grams) == (net, grams)
    proceeds = net * grams
    assert proceeds - proceeds * m.fee_bps // 10_000 >= hal  # the contract's fee rounds down
    assert net - PRICE_TICK < -(-hal * 10_000 // (grams * 9_900))  # the lowest such price on the tick
