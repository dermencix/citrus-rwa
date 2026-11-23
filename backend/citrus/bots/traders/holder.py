"""The holder seller (M7.6.4): a beneficiary who claimed produce and offers part of it on the
exchange before taking it to the Hal.

Most of a season's produce goes to the Hal (71% in kumluca-100). A holder who can wait a few days
first asks a little more on the exchange: at least what the Hal would pay for the same grams, and
`markup_bps` over the reference. What is not sold within `offer_days` goes to the Hal. This gives
the exchange a real supply: the market maker finds stock to quote both sides (M7.6.3's finding).

`offer_price` is the rule; `citrus simulate` uses it for the scenario's beneficiaries, and the
`HolderSeller` bot uses it in the sandbox.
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


class HolderSeller(Trader):
    name = "holder"

    def __init__(self, params: TraderParams, holder: HolderParams, seed: int) -> None:
        from dataclasses import replace

        super().__init__(replace(params, rest_life_days=holder.offer_days), seed)
        self.holder = holder
        self.offers = _Offers()

    def sells_to_hal(self, lot: LotMarket, market: MarketView) -> bool:
        since = self.offers.since.get(lot.lot_id)
        expired = since is not None and market.day >= since + self.holder.offer_days
        return lot.expiry_day >= market.day and (expired or in_hal_exit(lot.expiry_day - market.day, 0))

    def wishes(self, market: MarketView, account: AccountView) -> list[Wish]:
        out: list[Wish] = []
        for lot in sorted(market.lots, key=lambda x: x.lot_id):
            if lot.lot_id in self.offers.since or not lot.book_open or lot.expiry_day <= market.day:
                continue
            free = account.held(lot.lot_id) - account.pending_grams(lot.lot_id, SELL)
            free -= sum(o.remaining for o in account.orders if o.lot_id == lot.lot_id and o.side == SELL)
            if free < MIN_ORDER_GRAMS:
                continue
            price = offer_price(market, lot, free, self.holder.markup_bps)
            if price == 0:
                continue
            self.offers.since[lot.lot_id] = market.day
            out.append(Wish(lot.lot_id, SELL, price, free, False, "offer before the Hal"))
        return out
