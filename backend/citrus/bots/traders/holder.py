"""The holder seller (M7.6.4): a beneficiary who claimed produce and offers part of it on the
exchange before taking it to the Hal.

Most of a season's produce goes to the Hal (71% in kumluca-100). A holder who can wait a few days
first asks a little more on the exchange: at least what the Hal would pay for the same grams, and
`markup_bps` over the reference. What is not sold within `offer_days` has a last call: it is sold to
the bids whose proceeds after the taker fee are at least what the Hal would pay for the same grams,
and only the rest goes to the Hal. This gives the exchange a real supply, and the
market maker stock to quote both sides (M7.6.3's finding; the §19 stock-source trial).

`offer_price` and `last_call` are the rules; `citrus simulate` uses them for the scenario's
beneficiaries, and the `HolderSeller` bot uses them in the sandbox.
"""

from dataclasses import dataclass, field

from citrus.bots.common import BPS, AccountView, LotMarket, MarketView, ceil_div, ceil_tick, hal_floor
from citrus.bots.exit import in_hal_exit
from citrus.bots.traders.base import KG, SIM, Trader, TraderParams, Wish, check_ranges
from citrus.exchange.order import MIN_ORDER_GRAMS, SELL

RANGES: dict[str, tuple[int, int]] = {"markup_bps": (0, 5_000), "offer_days": (1, 30)}


@dataclass(frozen=True, slots=True)
class HolderParams:
    markup_bps: int = 300  # over the reference price
    offer_days: int = 5  # then the rest goes to the Hal
    last_call: bool = True  # ... after selling what it can to the bids at or over the Hal's price

    def __post_init__(self) -> None:
        check_ranges(self, RANGES)


def offer_price(market: MarketView, lot: LotMarket, grams: int, markup_bps: int) -> int:
    """The holder's ask: the reference plus the markup, never under what the Hal pays for the same
    grams; on the tick, rounded up. 0 when there is no reference at all."""
    anchor = market.anchor(lot.crop_id, lot.grade)
    if anchor == 0:
        return 0
    asked = ceil_tick(ceil_div(anchor * (BPS + markup_bps), BPS))
    return max(asked, hal_floor(market.hal.get((lot.crop_id, lot.grade)), grams, market.hal_budget))


def last_call(market: MarketView, lot: LotMarket, grams: int) -> tuple[int, int] | None:
    """What a lapsed offer's rest sells to the bids before the Hal: (limit price, grams), or None.
    The sale takes the bids and so pays the taker fee: the limit is the price whose proceeds after
    the fee match what the Hal pays for the grams taken (M7 review P3; a bid one tick over the Hal's
    average is not enough). Fewer grams fetch more a gram from the Hal, so the floor is checked again
    for the takeable amount, as a trader's taker sell does. The fills are at the bids' prices, at or
    over the limit. None when the Hal has no price for the lot (no floor to beat) or the bids at the
    floor hold less than an order."""
    product = market.hal.get((lot.crop_id, lot.grade))
    price = hal_floor(product, grams, market.hal_budget, market.fee_bps)
    if price == 0:
        return None
    while True:
        takeable = min(grams, sum(lv.grams for lv in lot.bids if lv.price_per_gram >= price))
        if takeable < MIN_ORDER_GRAMS:
            return None
        floor = hal_floor(product, takeable, market.hal_budget, market.fee_bps)
        if floor == 0:
            return None
        grams = takeable
        if price >= floor:
            return price, grams
        price = floor


def holder_trader_params() -> TraderParams:
    """Offers rest for `offer_days`; never bought, never cancelled at random."""
    return TraderParams(
        capital_wei=0,
        max_position_lot_g=0,
        max_position_total_g=0,
        max_order_g=100_000 * KG,
        max_orders_per_day=1_000,
        max_notional_per_day_wei=10**9 * SIM,
        participation_bps=BPS,
        cancel_bps=0,
        stop_buy_days=0,
        exit_days=0,
        exit_discount_bps=0,
        hal_exit_days=0,
        rest_life_days=5,
    )


@dataclass(slots=True)
class _Offers:
    since: dict[int, int] = field(default_factory=dict)  # lot -> the day it was first offered
    called: set[int] = field(default_factory=set)  # lots whose last call was made
    just_called: set[int] = field(default_factory=set)  # ... this round: no Hal sale until it ends


class HolderSeller(Trader):
    name = "holder"

    def __init__(self, params: TraderParams, holder: HolderParams, seed: int) -> None:
        from dataclasses import replace

        super().__init__(replace(params, rest_life_days=holder.offer_days), seed)
        self.holder = holder
        self.offers = _Offers()

    def _expired(self, lot: LotMarket, market: MarketView) -> bool:
        since = self.offers.since.get(lot.lot_id)
        return since is not None and market.day >= since + self.holder.offer_days

    def sells_to_hal(self, lot: LotMarket, market: MarketView) -> bool:
        if lot.lot_id in self.offers.just_called:
            return False  # the last call is in the book this round
        return lot.expiry_day >= market.day and (
            self._expired(lot, market) or in_hal_exit(lot.expiry_day - market.day, 0)
        )

    def wishes(self, market: MarketView, account: AccountView) -> list[Wish]:
        out: list[Wish] = []
        self.offers.just_called.clear()
        for lot in sorted(market.lots, key=lambda x: x.lot_id):
            if not lot.book_open or lot.expiry_day < market.day:
                continue
            selling = [o for o in account.orders if o.lot_id == lot.lot_id and o.side == SELL]
            free = account.held(lot.lot_id) - account.pending_grams(lot.lot_id, SELL)
            free -= sum(o.remaining for o in selling)
            if lot.lot_id in self.offers.since:
                # The offer lapsed: once, the last call to the bids before the Hal.
                if (
                    not self.holder.last_call
                    or lot.lot_id in self.offers.called
                    or selling
                    or not self._expired(lot, market)
                ):
                    continue
                self.offers.called.add(lot.lot_id)
                call = last_call(market, lot, free) if free >= MIN_ORDER_GRAMS else None
                if call is not None:
                    self.offers.just_called.add(lot.lot_id)
                    out.append(Wish(lot.lot_id, SELL, call[0], call[1], True, "last call before the Hal"))
                continue
            if free < MIN_ORDER_GRAMS or lot.expiry_day <= market.day:
                continue
            price = offer_price(market, lot, free, self.holder.markup_bps)
            if price == 0:
                continue
            self.offers.since[lot.lot_id] = market.day
            out.append(Wish(lot.lot_id, SELL, price, free, False, "offer before the Hal"))
        return out
