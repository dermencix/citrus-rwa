"""The Hal arbitrageur (M7.6.2): buys asks the Hal would pay more for, and sells them to the Hal.

For a lot whose product the Hal buys, it walks the asks from the cheapest and takes as many grams g
as keep

    hal_total(g) · (1 − min_edge) ≥ Σ price·grams + taker fee

where hal_total is what the Hal pays today for g grams after its purchases so far and after the
grams the arbitrageur already holds of the product (they will use the same daily quota). It only
takes, never rests. Once a purchase is settled and nothing of the lot is open or unsettled, it sells
what it holds to the Hal at once (not only in the exit window). If the Hal's quota fills meanwhile
(settlement is not instant), the shared exit rule handles what is left.

It keeps sellers honest: an ask under the Hal's price does not survive long when an arbitrageur is
around.
"""

from dataclasses import dataclass

from citrus.bots.common import (
    BPS,
    AccountView,
    HalProduct,
    LotMarket,
    MarketView,
    hal_total,
    others,
    taker_fee,
)
from citrus.bots.exit import may_buy
from citrus.bots.traders.base import KG, Trader, TraderParams, Wish, check_ranges, position
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, SELL

RANGES: dict[str, tuple[int, int]] = {"min_edge_bps": (0, 5_000)}


@dataclass(frozen=True, slots=True)
class ArbitrageParams:
    min_edge_bps: int = 100  # at least 1% left after the fee

    def __post_init__(self) -> None:
        check_ranges(self, RANGES)


def arbitrage_trader_params() -> TraderParams:
    return TraderParams(
        capital_wei=20_000 * 10**18,
        max_position_lot_g=1_000 * KG,
        max_position_total_g=2_000 * KG,
        max_order_g=200 * KG,
        max_orders_per_day=100,
        max_notional_per_day_wei=50_000 * 10**18,
        participation_bps=BPS,  # looks every round
        cancel_bps=BPS,  # a taker's leftover never rests long
        stop_buy_days=1,
        exit_days=1,
        hal_exit_days=0,
    )


def profitable_grams(
    product: HalProduct, asks: list[tuple[int, int]], fee_bps: int, budget: int, edge_bps: int, max_g: int
) -> tuple[int, int, int]:
    """(grams, worst price, cost with the fee) of the most profitable take from `asks` (price,
    grams; cheapest first): every gram taken pays for itself, i.e. what the Hal pays extra for it,
    less the edge, covers its price and fee. The Hal's price per extra gram falls and the asks' price
    rises, so the walk stops at the first gram that does not pay (found by bisection within its
    level)."""

    def total(g: int) -> int | None:
        return 0 if g == 0 else hal_total(product, g, budget)

    def gram_pays(g: int, price: int) -> bool:
        """The g-th gram, bought at `price`, still pays."""
        before, after = total(g - 1), total(g)
        if before is None or after is None:
            return False
        return (after - before) * (BPS - edge_bps) >= price * (BPS + fee_bps)

    def pays(taken: int, extra: int, price: int) -> bool:
        return gram_pays(taken + extra, price)

    taken, cost, worst = 0, 0, 0
    for price, grams in asks:
        room = min(grams, max_g - taken)
        if room <= 0:
            break
        if pays(taken, room, price):
            taken, cost, worst = taken + room, cost + price * room + taker_fee(price, room, fee_bps), price
            continue
        lo, hi = 0, room  # pays(lo) holds (nothing taken), pays(hi) does not
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if pays(taken, mid, price):
                lo = mid
            else:
                hi = mid
        if lo:
            taken, cost, worst = taken + lo, cost + price * lo + taker_fee(price, lo, fee_bps), price
        break
    return taken, worst, cost


class HalArbitrageur(Trader):
    name = "arbitrage"

    def __init__(self, params: TraderParams, arb: ArbitrageParams, seed: int) -> None:
        super().__init__(params, seed)
        self.arb = arb

    def sells_to_hal(self, lot: LotMarket, market: MarketView) -> bool:
        return lot.expiry_day >= market.day  # whenever it holds something the Hal can take

    def wishes(self, market: MarketView, account: AccountView) -> list[Wish]:
        out: list[tuple[int, Wish]] = []
        held_by_product: dict[tuple[int, int], int] = {}
        for lot in market.lots:
            key = (lot.crop_id, lot.grade)
            held_by_product[key] = held_by_product.get(key, 0) + max(0, position(account, lot.lot_id))
        for lot in sorted(market.lots, key=lambda x: x.lot_id):
            p = market.hal.get((lot.crop_id, lot.grade))
            if p is None or p.ref_price_per_gram == 0 or not lot.book_open:
                continue
            if not may_buy(lot.expiry_day - market.day, self.base.stop_buy_days, self.base.hal_exit_days):
                continue
            # The grams it already holds of the product will use the Hal's quota first.
            waiting = held_by_product.get((lot.crop_id, lot.grade), 0)
            product = HalProduct(
                p.ref_price_per_gram, p.daily_limit_g, p.slope_bps, p.bought_today_g + waiting
            )
            own = [o for o in account.orders if o.lot_id == lot.lot_id]
            asks = [(lv.price_per_gram, lv.grams) for lv in others(lot.asks, own, SELL)]
            grams, worst, cost = profitable_grams(
                product, asks, market.fee_bps, market.hal_budget, self.arb.min_edge_bps, self.base.max_order_g
            )
            if grams < MIN_ORDER_GRAMS:
                continue
            gain = (hal_total(product, grams, market.hal_budget) or 0) - cost
            out.append((gain, Wish(lot.lot_id, BUY, worst, grams, True, f"{grams} g under the Hal's price")))
        out.sort(key=lambda x: (-x[0], x[1].lot_id))
        return [w for _, w in out]
