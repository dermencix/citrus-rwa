"""The rules every bot decision keeps (M7.6.4's strict mode). Pure.

The sandbox's strict mode (`SandboxConfig.strict`) checks each decision against these before it
acts on it and stops at the first breach: a stress run then proves that no bot crossed its limits
under strain, not just that the exchange refused what it should. The per-strategy property tests
(`tests/bots/test_market_maker.py`, `tests/bots/test_traders.py`) check more, on random worlds;
these are the rules common to all, plus each kind's own capital and size limits.
"""

from citrus.bots.common import AccountView, Decision, MarketView, hal_floor
from citrus.bots.exit import may_buy, may_sell
from citrus.exchange.checks import buy_cost
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, PRICE_TICK, SELL


def violations(strategy: object, market: MarketView, account: AccountView, decision: Decision) -> list[str]:
    """What is wrong with a decision, in words; empty when it keeps every rule."""
    from citrus.bots.market_maker import MarketMakerStrategy
    from citrus.bots.traders.base import Trader

    out: list[str] = []
    act = decision.actions
    lots = {lv.lot_id: lv for lv in market.lots}
    own = {o.order_hash: o for o in account.orders}
    if len(set(act.cancel)) != len(act.cancel) or not set(act.cancel) <= set(own):
        out.append("cancels an order twice or one that is not its own")
    still_open = [o for h, o in own.items() if h not in set(act.cancel)]

    trader = strategy.base if isinstance(strategy, Trader) else None
    if isinstance(strategy, MarketMakerStrategy):
        cap = strategy.params.capital_cap_wei
    elif trader is not None:
        cap = trader.capital_wei
    else:
        cap = account.sim_balance
    for q in act.place:
        lv = lots.get(q.lot_id)
        if lv is None or not lv.book_open:
            out.append(f"lot {q.lot_id}: not on the market")
            continue
        if q.price_per_gram <= 0 or q.price_per_gram % PRICE_TICK:
            out.append(f"lot {q.lot_id}: price off the tick")
        if q.amount < MIN_ORDER_GRAMS:
            out.append(f"lot {q.lot_id}: under the minimum")
        if not market.day <= q.valid_until_day <= lv.expiry_day:
            out.append(f"lot {q.lot_id}: valid until day {q.valid_until_day}")
        if trader is not None:
            days_left = lv.expiry_day - market.day
            if q.amount > trader.max_order_g:
                out.append(f"lot {q.lot_id}: order over its size limit")
            if q.side == BUY and not may_buy(days_left, trader.stop_buy_days, trader.hal_exit_days):
                out.append(f"lot {q.lot_id}: buys in its last days")
            if q.side == SELL:
                if not may_sell(days_left, trader.hal_exit_days):
                    out.append(f"lot {q.lot_id}: sells in its Hal window")
                # A sale that may take pays the taker fee out of its proceeds (M7 review P3).
                fee = 0 if q.post_only else market.fee_bps
                floor = hal_floor(market.hal.get((lv.crop_id, lv.grade)), q.amount, market.hal_budget, fee)
                if q.price_per_gram < floor:
                    out.append(f"lot {q.lot_id}: sells under what the Hal pays")
    if trader is not None and len(act.place) > trader.max_orders_per_day:
        out.append("more orders than its daily limit")

    if any(q.side == BUY for q in act.place):
        notional = sum(o.price_per_gram * o.remaining for o in still_open if o.side == BUY)
        notional += sum(q.price_per_gram * q.amount for q in act.place if q.side == BUY)
        budget = min(cap, account.sim_balance, account.sim_allowance)
        if buy_cost(notional, market.fee_bps) + account.pending_cost() > budget:
            out.append("bids and unsettled buys exceed its capital")
    for lot_id in sorted({q.lot_id for q in act.place if q.side == SELL}):
        sells = sum(q.amount for q in act.place if q.side == SELL and q.lot_id == lot_id)
        sells += sum(o.remaining for o in still_open if o.side == SELL and o.lot_id == lot_id)
        if sells > account.held(lot_id) - account.pending_grams(lot_id, SELL):
            out.append(f"lot {lot_id}: sells more than it holds")
    for sale in act.hal_sales:
        if not 0 < sale.grams <= account.held(sale.lot_id):
            out.append(f"lot {sale.lot_id}: Hal sale of {sale.grams} g it does not hold")
    return out
