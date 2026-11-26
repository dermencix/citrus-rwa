"""What every trader bot shares (M7.6.2): parameters with ranges, its own state, and the layer that
turns a strategy's wishes into orders the API accepts and the risk limits allow. Pure.

A strategy says what it would like ("buy up to 12 kg of lot 3 at 25.40 or better, take now"); this
layer applies, in order:

* the exchange's shape: tick (bids down, asks up), at least 1 kg, at most `max_order_g`;
* the last days of the lot (`exit.py`): no buys `stop_buy_days` before the end, no exchange sales in
  the Hal window (everything is cancelled and the rest sold to the Hal);
* no short sales: a sell never exceeds what is held minus open and unsettled sells;
* the Hal floor (ZI-C's cost constraint): a sell is never cheaper than what the Hal pays for the
  same grams; a sell that would be is not made (the bot sells to the Hal in its exit instead);
* the position caps per lot and in total (held + unsettled + open buys);
* the capital: open buys + unsettled buys + this order, with the taker fee, by the API's
  `buy_cost` rule, within min(capital, balance, allowance);
* the day's caps: orders and notional per day;
* the stop-loss: when a lot is marked (at the Hal's price) `stop_loss_bps` below what was paid,
  only sales in it.

A taker order is sized to the other side's depth up to its limit, so it leaves little to rest; it
lives until the end of the day. A resting order is post-only and lives `rest_life_days`.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from citrus.bots.common import (
    BPS,
    AccountView,
    Actions,
    Decision,
    LotMarket,
    MarketView,
    OwnOrder,
    Quote,
    ceil_tick,
    floor_tick,
    hal_floor,
    max_buy_grams,
    others,
)
from citrus.bots.exit import ExitLot, hal_exit, in_hal_exit, may_buy, may_sell
from citrus.exchange.checks import buy_cost
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, SELL

SIM = 10**18
KG = 1_000


def check_ranges(obj: Any, ranges: Mapping[str, tuple[int, int]]) -> None:
    """Every field named in `ranges` is an integer within its (inclusive) range."""
    for name, (low, high) in ranges.items():
        value = getattr(obj, name)
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise ValueError(f"{name} must be an integer in [{low}, {high}], got {value!r}")


TRADER_RANGES: dict[str, tuple[int, int]] = {
    "capital_wei": (0, 10**12 * SIM),
    "max_position_lot_g": (0, 100_000 * KG),
    "max_position_total_g": (0, 1_000_000 * KG),
    "max_order_g": (MIN_ORDER_GRAMS, 100_000 * KG),
    "max_orders_per_day": (0, 10_000),
    "max_notional_per_day_wei": (0, 10**12 * SIM),
    "participation_bps": (0, BPS),
    "cancel_bps": (0, BPS),
    "stop_loss_bps": (0, BPS),
    "stop_buy_days": (0, 60),
    "exit_days": (0, 60),
    "exit_discount_bps": (0, 2_000),
    "hal_exit_days": (0, 30),
    "hal_slippage_bps": (0, 2_000),
    "rest_life_days": (0, 30),
}


@dataclass(frozen=True, slots=True)
class TraderParams:
    """Budget and risk limits every trader has (defaults: a small private trader)."""

    capital_wei: int = 5_000 * SIM  # SIM its bids and unsettled buys may tie up
    max_position_lot_g: int = 200 * KG
    max_position_total_g: int = 500 * KG
    max_order_g: int = 20 * KG
    max_orders_per_day: int = 20
    max_notional_per_day_wei: int = 2_000 * SIM
    participation_bps: int = 2_000  # chance to act in a round (a Poisson arrival in discrete time)
    cancel_bps: int = 500  # chance a resting order is cancelled in a round
    stop_loss_bps: int = 1_000  # a lot marked this far below its cost: only sales
    stop_buy_days: int = 3
    exit_days: int = 4
    exit_discount_bps: int = 300
    hal_exit_days: int = 0
    hal_slippage_bps: int = 100
    rest_life_days: int = 1  # a resting order's last day is today + this

    def __post_init__(self) -> None:
        check_ranges(self, TRADER_RANGES)
        if self.max_position_lot_g > self.max_position_total_g:
            raise ValueError("max_position_lot_g must not exceed max_position_total_g")
        if self.stop_buy_days < self.hal_exit_days:
            raise ValueError("stop_buy_days must be at least hal_exit_days")


@dataclass(frozen=True, slots=True)
class Wish:
    """What a strategy would like to do in a lot."""

    lot_id: int
    side: int
    limit_price: int  # the worst price accepted (wei/g), before rounding to the tick
    grams: int
    take: bool  # True: take what the other side offers up to the limit; False: rest in the book
    why: str = ""


@dataclass(slots=True)
class TraderState:
    day: int = -1
    orders_today: int = 0
    notional_today: int = 0

    def roll(self, day: int) -> None:
        if day != self.day:
            self.day, self.orders_today, self.notional_today = day, 0, 0


def new_rng(seed: int) -> np.random.Generator:
    return np.random.Generator(np.random.PCG64(seed))


def mid_price(lot: LotMarket, anchor: int) -> int:
    """Book mid; else the last trade; else the anchor."""
    if lot.bids and lot.asks:
        return (lot.bids[0].price_per_gram + lot.asks[0].price_per_gram) // 2
    if lot.trades:
        return lot.trades[-1]
    return anchor


def position(account: AccountView, lot_id: int) -> int:
    """Held + unsettled buys - unsettled sells."""
    return account.held(lot_id) + account.pending_grams(lot_id, BUY) - account.pending_grams(lot_id, SELL)


class Trader:
    """A trader bot: its own state and random generator, a strategy's `wishes`, and the limits."""

    name = "trader"

    def __init__(self, params: TraderParams, seed: int) -> None:
        self.base = params
        self.rng = new_rng(seed)
        self.state = TraderState()

    # A strategy implements this: what it would like to do this round (participation already drawn).
    def wishes(self, market: MarketView, account: AccountView) -> list[Wish]:
        raise NotImplementedError

    def sells_to_hal(self, lot: LotMarket, market: MarketView) -> bool:
        """Whether what it holds of the lot goes to the Hal now: in the lot's exit window."""
        return in_hal_exit(lot.expiry_day - market.day, self.base.hal_exit_days)

    def decide(self, market: MarketView, account: AccountView) -> Decision:
        p = self.base
        self.state.roll(market.day)
        lots = {lot.lot_id: lot for lot in market.lots}
        notes: list[str] = []
        cancel: list[str] = []

        # Housekeeping: orders of lots gone or in their Hal window are cancelled; resting orders
        # are cancelled at random (a cancellation rate, as in zero-intelligence order flow).
        for o in account.orders:
            lot = lots.get(o.lot_id)
            if (
                lot is None
                or in_hal_exit(lot.expiry_day - market.day, p.hal_exit_days)
                or self.rng.integers(BPS) < p.cancel_bps
            ):
                cancel.append(o.order_hash)
        cancelled = set(cancel)
        open_orders = [o for o in account.orders if o.order_hash not in cancelled]

        place: list[Quote] = []
        if self.rng.integers(BPS) < p.participation_bps:
            for wish in self.wishes(market, account):
                lot = lots.get(wish.lot_id)
                if lot is None:
                    continue
                quote, why = self._shape(wish, lot, market, account, open_orders, place)
                if quote is None:
                    notes.append(f"lot {wish.lot_id} {'buy' if wish.side == BUY else 'sell'}: {why}")
                    continue
                place.append(quote)
                self.state.orders_today += 1
                if quote.side == BUY:
                    self.state.notional_today += quote.price_per_gram * quote.amount

        busy = {o.lot_id for o in account.orders} | {f.lot_id for f in account.pending}
        hal_sales, exit_notes = hal_exit(
            (
                ExitLot(lot.lot_id, lot.crop_id, lot.grade, account.held(lot.lot_id), lot.lot_id in busy)
                for lot in market.lots
                if self.sells_to_hal(lot, market)
            ),
            market.hal,
            market.hal_budget,
            p.hal_slippage_bps,
        )
        notes.extend(exit_notes)
        open_notional = sum(o.price_per_gram * o.remaining for o in open_orders if o.side == BUY)
        new_notional = sum(q.price_per_gram * q.amount for q in place if q.side == BUY)
        notional = open_notional + new_notional
        return Decision(
            Actions(tuple(cancel), tuple(place), tuple(hal_sales), tuple(notes)),
            kept=len(open_orders),
            budget=self.budget(account),
            commitment=(buy_cost(notional, market.fee_bps) if notional else 0) + account.pending_cost(),
            position_g=sum(max(0, position(account, lot_id)) for lot_id in lots),
        )

    def budget(self, account: AccountView) -> int:
        return min(self.base.capital_wei, account.sim_balance, account.sim_allowance)

    # ------------------------------------------------------------------ the limits

    def _shape(
        self,
        wish: Wish,
        lot: LotMarket,
        market: MarketView,
        account: AccountView,
        open_orders: list[OwnOrder],
        placed: list[Quote],
    ) -> tuple[Quote | None, str]:
        p = self.base
        days_left = lot.expiry_day - market.day
        if not lot.book_open or days_left < 0:
            return None, "the book is not open"
        if self.state.orders_today >= p.max_orders_per_day:
            return None, "the day's order cap is reached"
        product = market.hal.get((lot.crop_id, lot.grade))
        same_lot: list[OwnOrder | _Open] = [o for o in open_orders if o.lot_id == lot.lot_id]
        same_lot += [_as_open(q) for q in placed if q.lot_id == lot.lot_id]
        grams = min(wish.grams, p.max_order_g)

        if wish.side == BUY:
            if not may_buy(days_left, p.stop_buy_days, p.hal_exit_days):
                return None, "too close to the lot's last day to buy"
            if self._stopped(lot, market, account):
                return None, "stop-loss: only sales in this lot"
            price = floor_tick(wish.limit_price)
            if price <= 0:
                return None, "no positive price"
            own_asks = [o.price_per_gram for o in same_lot if o.side == SELL]
            if own_asks and price >= min(own_asks):
                return None, "would meet the bot's own sell"
            asks = others(lot.asks, same_lot, SELL)
            best_ask = asks[0].price_per_gram if asks else None
            take = best_ask is not None and price >= best_ask
            if wish.take and take:
                grams = min(grams, sum(lv.grams for lv in asks if lv.price_per_gram <= price))
            elif wish.take:
                return None, "nothing to take at the limit"
            # Position caps: held + unsettled + open buys.
            open_buys_lot = sum(o.remaining for o in same_lot if o.side == BUY)
            open_buys_all = sum(o.remaining for o in open_orders if o.side == BUY) + sum(
                q.amount for q in placed if q.side == BUY
            )
            room_lot = p.max_position_lot_g - max(0, position(account, lot.lot_id)) - open_buys_lot
            total_pos = sum(max(0, position(account, x.lot_id)) for x in market.lots)
            room_total = p.max_position_total_g - total_pos - open_buys_all
            grams = min(grams, room_lot, room_total)
            # Capital, by the API's rule, over every open buy.
            notional = sum(o.price_per_gram * o.remaining for o in open_orders if o.side == BUY) + sum(
                q.price_per_gram * q.amount for q in placed if q.side == BUY
            )
            grams = min(
                grams,
                max_buy_grams(price, notional, account.pending_cost(), self.budget(account), market.fee_bps),
            )
            day_room = p.max_notional_per_day_wei - self.state.notional_today
            grams = min(grams, max(0, day_room) // price)
            if grams < MIN_ORDER_GRAMS:
                return None, "no room: capital, position or the day's notional cap"
            valid = market.day if take else min(market.day + p.rest_life_days, lot.expiry_day)
            return Quote(lot.lot_id, BUY, 0, price, grams, valid, post_only=not take), ""

        # Sell.
        if not may_sell(days_left, p.hal_exit_days):
            return None, "in the Hal window: the rest goes to the Hal"
        open_sells = sum(o.remaining for o in same_lot if o.side == SELL)
        free = account.held(lot.lot_id) - account.pending_grams(lot.lot_id, SELL) - open_sells
        grams = min(grams, free)
        if grams < MIN_ORDER_GRAMS:
            return None, "nothing free to sell"
        discount = p.exit_discount_bps if days_left <= p.exit_days else 0
        price = ceil_tick(wish.limit_price * (BPS - discount) // BPS)
        floor = hal_floor(product, grams, market.hal_budget)
        if price < floor:
            price = floor  # never cheaper than the Hal (ZI-C's cost constraint)
        own_bids = [o.price_per_gram for o in same_lot if o.side == BUY]
        if own_bids and price <= max(own_bids):
            return None, "would meet the bot's own buy"
        bids = others(lot.bids, same_lot, BUY)
        best_bid = bids[0].price_per_gram if bids else None
        take = best_bid is not None and price <= best_bid
        # Taking only what the bids hold shrinks the order, and the Hal pays more a gram for fewer
        # grams: the floor is checked again for the smaller amount (the price only rises, so this
        # ends once the price passes the best bid). A taking sale pays the taker fee, so its floor is
        # the Hal's price after the fee (M7 review P3).
        while wish.take and take:
            takeable = min(grams, sum(lv.grams for lv in bids if lv.price_per_gram >= price))
            if takeable < MIN_ORDER_GRAMS:
                return None, "too little to take at the limit"
            floor = hal_floor(product, takeable, market.hal_budget, market.fee_bps)
            grams = takeable
            if price >= floor:
                break
            price = floor
            take = best_bid is not None and price <= best_bid
        if wish.take and not take:
            return None, "nothing to take at the limit"
        valid = market.day if take else min(market.day + p.rest_life_days, lot.expiry_day)
        return Quote(lot.lot_id, SELL, 0, price, grams, valid, post_only=not take), ""

    def _stopped(self, lot: LotMarket, market: MarketView, account: AccountView) -> bool:
        cost = account.cost_basis.get(lot.lot_id)
        held = account.held(lot.lot_id)
        if not cost or not held:
            return False
        mark = hal_floor(market.hal.get((lot.crop_id, lot.grade)), held, market.hal_budget) or market.anchor(
            lot.crop_id, lot.grade
        )
        return mark * BPS < cost * (BPS - self.base.stop_loss_bps)


@dataclass(frozen=True, slots=True)
class _Open:
    lot_id: int
    side: int
    price_per_gram: int
    remaining: int


def _as_open(q: Quote) -> _Open:
    return _Open(q.lot_id, q.side, q.price_per_gram, q.amount)


def uniform_grams(rng: np.random.Generator, low: int, high: int, step: int = 100) -> int:
    """A size between low and high in whole steps (100 g by default)."""
    if high <= low:
        return low
    return low + int(rng.integers(0, (high - low) // step + 1)) * step


StrategyFactory = Callable[[dict[str, Any], int], Trader]
