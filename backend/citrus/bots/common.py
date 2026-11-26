"""What every exchange bot shares (M7.6): the market and account it sees, the actions it asks for,
and the integer arithmetic of ticks, the Hal's price and the API's capital rule. Pure.

Prices are SIM-wei per gram, amounts grams, money SIM-wei: integers only, as on chain.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from citrus.exchange.checks import buy_cost
from citrus.exchange.order import BUY, PRICE_TICK
from citrus.simulation.model import hal_quote

BPS = 10_000


# ---------------------------------------------------------------------------- the market


@dataclass(frozen=True, slots=True)
class HalProduct:
    """`HalBuyer.product(crop, grade)` and today's purchases of it."""

    ref_price_per_gram: int  # 0 if the product is not configured
    daily_limit_g: int
    slope_bps: int
    bought_today_g: int

    @property
    def room_g(self) -> int:
        return max(0, self.daily_limit_g - self.bought_today_g)


@dataclass(frozen=True, slots=True)
class Level:
    price_per_gram: int
    grams: int


@dataclass(frozen=True, slots=True)
class LotMarket:
    lot_id: int
    crop_id: int
    grade: int
    expiry_day: int
    book_open: bool  # the engine has the lot's book and it is open
    bids: tuple[Level, ...]  # the whole book, best first, everyone's orders
    asks: tuple[Level, ...]
    trades: tuple[int, ...] = ()  # prices of the lot's settled trades, oldest first (recent ones)


@dataclass(frozen=True, slots=True)
class MarketView:
    """What every bot sees in one round; read once per round."""

    day: int
    fee_bps: int
    hal_budget: int  # SIM the Hal holds to pay with
    hal: Mapping[tuple[int, int], HalProduct]  # (crop, grade) -> product
    lots: tuple[LotMarket, ...]
    # (crop, grade) -> the feed's latest price, only when fresh.
    feed: Mapping[tuple[int, int], int] = field(default_factory=dict)
    # (crop, grade) -> (day, price) of the reference price over the last days, oldest first.
    history: Mapping[tuple[int, int], tuple[tuple[int, int], ...]] = field(default_factory=dict)
    # (crop, grade) -> expected change of the price by the forecast horizon, in bps of today's price
    # (M6.1, as-of); absent when there is no forecast.
    forecast_bps: Mapping[tuple[int, int], int] = field(default_factory=dict)

    def anchor(self, crop_id: int, grade: int) -> int:
        """The reference price: the Hal's, else the fresh feed price, else 0."""
        product = self.hal.get((crop_id, grade))
        if product is not None and product.ref_price_per_gram > 0:
            return product.ref_price_per_gram
        return self.feed.get((crop_id, grade), 0)

    def lot(self, lot_id: int) -> LotMarket | None:
        return next((lot for lot in self.lots if lot.lot_id == lot_id), None)


@dataclass(frozen=True, slots=True)
class OwnOrder:
    order_hash: str
    lot_id: int
    side: int
    price_per_gram: int
    remaining: int
    valid_until_day: int


@dataclass(frozen=True, slots=True)
class PendingFill:
    """A matched fill of the bot that is not settled (or busted) yet."""

    lot_id: int
    side: int  # the bot's side
    amount: int
    cost: int  # SIM a buy pays at settlement (fee included when it took); 0 for a sell


@dataclass(frozen=True, slots=True)
class AccountView:
    """One bot's own state in a round."""

    trader: str
    sim_balance: int
    sim_allowance: int
    holdings: Mapping[int, int]  # lot -> grams held
    orders: tuple[OwnOrder, ...]
    pending: tuple[PendingFill, ...]
    # lot -> average price paid per gram for what is held (settled buys, oldest sold first); absent
    # for grams the bot did not buy (an endowment).
    cost_basis: Mapping[int, int] = field(default_factory=dict)

    def held(self, lot_id: int) -> int:
        return self.holdings.get(lot_id, 0)

    def pending_grams(self, lot_id: int, side: int) -> int:
        return sum(f.amount for f in self.pending if f.lot_id == lot_id and f.side == side)

    def pending_cost(self) -> int:
        return sum(f.cost for f in self.pending if f.side == BUY)


# ---------------------------------------------------------------------------- actions


@dataclass(frozen=True, slots=True)
class Quote:
    lot_id: int
    side: int
    level: int
    price_per_gram: int
    amount: int
    valid_until_day: int
    post_only: bool = True


@dataclass(frozen=True, slots=True)
class HalSale:
    lot_id: int
    grams: int
    min_price_per_gram: int
    expected_total: int


@dataclass(frozen=True, slots=True)
class Actions:
    """What a bot does in a round, in this order: cancel, place, sell to the Hal."""

    cancel: tuple[str, ...] = ()
    place: tuple[Quote, ...] = ()
    hal_sales: tuple[HalSale, ...] = ()
    notes: tuple[str, ...] = ()

    def is_empty(self) -> bool:
        return not (self.cancel or self.place or self.hal_sales)


# ---------------------------------------------------------------------------- arithmetic


def floor_tick(price: int) -> int:
    return price - price % PRICE_TICK


def ceil_tick(price: int) -> int:
    return -(-price // PRICE_TICK) * PRICE_TICK


def ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def taker_fee(price: int, grams: int, fee_bps: int) -> int:
    """`CitrusSpotSettlement.quote`: the fee is rounded down."""
    return price * grams * fee_bps // BPS


def hal_total(product: HalProduct | None, grams: int, hal_budget: int) -> int | None:
    """What the Hal would pay for `grams` now, or None if it cannot take them (not configured,
    daily quota, budget)."""
    if product is None or product.ref_price_per_gram == 0 or grams <= 0 or grams > product.room_g:
        return None
    total = hal_quote(
        product.ref_price_per_gram, product.bought_today_g, grams, product.daily_limit_g, product.slope_bps
    )
    return total if total <= hal_budget else None


def hal_sellable(product: HalProduct, grams: int, hal_budget: int) -> int:
    """The most of `grams` the Hal can take now (quota and budget)."""
    hi = min(grams, product.room_g)
    if hi <= 0 or product.ref_price_per_gram == 0:
        return 0
    if hal_total(product, hi, hal_budget) is not None:
        return hi
    lo = 0  # hal_total(lo) fits (0 trivially), hal_total(hi) does not
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if hal_total(product, mid, hal_budget) is not None:
            lo = mid
        else:
            hi = mid
    return lo


def hal_floor(product: HalProduct | None, grams: int, hal_budget: int, fee_bps: int = 0) -> int:
    """The lowest price per gram worth selling `grams` at instead of taking them to the Hal (0 if
    the Hal cannot take them, so there is no floor), on the tick, rounded up.

    A resting (maker) sale pays no fee: the floor is the Hal's average for the grams. A sale that
    takes a bid pays the taker fee out of its proceeds (M7 review P3): the floor is the price whose
    proceeds after the fee still match the Hal, `price * g * (BPS - fee) >= total * BPS`. The
    contract rounds the fee down, so the real proceeds are never lower."""
    total = hal_total(product, grams, hal_budget)
    return 0 if total is None else ceil_tick(ceil_div(total * BPS, grams * (BPS - fee_bps)))


def max_buy_grams(price: int, notional: int, pending_cost: int, budget: int, fee_bps: int) -> int:
    """The most grams at `price` that keep buy_cost(notional + price*g) + pending within budget."""
    room = budget - pending_cost
    if room <= 0 or buy_cost(notional, fee_bps) > room:
        return 0
    grams = max(0, (room * BPS // (BPS + fee_bps) - notional) // price)
    while grams > 0 and buy_cost(notional + price * grams, fee_bps) > room:
        grams -= 1
    return grams


class OrderLike(Protocol):
    @property
    def side(self) -> int: ...
    @property
    def price_per_gram(self) -> int: ...
    @property
    def remaining(self) -> int: ...


def others(levels: Iterable[Level], own: Iterable[OrderLike], side: int) -> list[Level]:
    """A book side without the bot's own open orders."""
    mine: dict[int, int] = {}
    for o in own:
        if o.side == side:
            mine[o.price_per_gram] = mine.get(o.price_per_gram, 0) + o.remaining
    out = []
    for lv in levels:
        grams = lv.grams - mine.get(lv.price_per_gram, 0)
        if grams > 0:
            out.append(Level(lv.price_per_gram, grams))
    return out


def side_name(side: int) -> str:
    return "bid" if side == BUY else "ask"


# ---------------------------------------------------------------------------- strategies


@dataclass(frozen=True, slots=True)
class Decision:
    """A strategy's answer for one round, with what the round report shows of it."""

    actions: Actions
    kept: int = 0  # open orders left in place
    budget: int = 0  # SIM the bot's bids may tie up
    commitment: int = 0  # what its bids and unsettled buys need (the API's rule)
    position_g: int = 0


class Strategy(Protocol):
    """A bot's mind: pure given its own state (counters, random generator). The same strategy runs
    on the live stack (`citrus bots run`), in the sandbox and later inside `citrus simulate`."""

    def decide(self, market: MarketView, account: AccountView) -> Decision: ...
