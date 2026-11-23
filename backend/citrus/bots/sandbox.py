"""The sandbox (M7.6.2): an exchange in memory, to run bots for hundreds of seeded days in seconds.
M7.6.3 measures the market in it; M7.6.4 stresses it.

What it keeps the same as the real system:

* **The book** follows the Rust engine (`engine/src/engine.rs`): price-time priority, fills at the
  maker's price, a post-only order that would cross is rejected, a taker meeting its own trader's
  order has its remainder cancelled, orders past their last day or their lot's last day expire when
  the day advances, ticks of 0.01 SIM/kg and at least 1 kg. `tests/integration/test_sandbox_fidelity.py`
  replays a sandbox run on the real engine and compares the fills.
* **Order intake** follows the API (`citrus/exchange/checks.py`): a sell needs the lot balance for
  its open sells, unsettled sells and itself; a buy needs SIM for `buy_cost` of every open buy plus
  itself, and for the unsettled buys.
* **Settlement** follows `CitrusSpotSettlement`: the taker pays the fee (rounded down) on top of a
  buy or out of a sell; settled `settle_delay_rounds` rounds after the match. A fill whose buyer or
  seller cannot pay any more is busted (nothing moves; the culprit order, if open, is closed).
  Unlike the engine, the counterparty is not put back in the book; the tests expect no busts.
* **The Hal** follows `HalBuyer`: the integer area-under-the-price formula (`hal_quote`), a daily
  quota per product and a SIM budget.

What it adds: a clock of `rounds_per_day` rounds, a reference price path per product (constant, a
daily log-normal random walk, a given series, a shock) that drives the Hal's reference and the feed,
endowments (who holds the produce at the start) and an optional oracle forecast for the informed
trader. Everything is integer and seeded: the same config and seed give the same run (`log_hash`).
"""

import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from citrus.bots.common import (
    BPS,
    AccountView,
    HalProduct,
    Level,
    LotMarket,
    MarketView,
    OwnOrder,
    PendingFill,
    Strategy,
    floor_tick,
    hal_total,
    taker_fee,
)
from citrus.exchange.checks import buy_cost
from citrus.exchange.metrics.tape import BookOrder, BookState, Settlement, TakerOrder, Tape, Trade
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, PRICE_TICK, SELL

SIM = 10**18
KG = 1_000
UNLIMITED = 2**256 - 1
TRADES_KEPT = 50
HISTORY_DAYS = 60


# ---------------------------------------------------------------------------- configuration


@dataclass(frozen=True, slots=True)
class PricePath:
    """The reference price of a product, day by day."""

    start_wei: int  # per gram
    kind: str = "constant"  # constant | walk | series
    sigma_bps: int = 0  # walk: daily standard deviation of the log change
    series: tuple[int, ...] = ()  # series: price per day from day 0 (the last repeats)
    shock_day: int | None = None  # from this day on the price is multiplied by (1 + shock)
    shock_bps: int = 0
    # More shocks (M7.6.4): (day, bps); from each day on the price is the path times (1 + bps),
    # until the next one (a shock of 0 bps ends the last). Not cumulative.
    shocks: tuple[tuple[int, int], ...] = ()

    def level_bps(self, day: int) -> int:
        level = self.shock_bps if self.shock_day is not None and day >= self.shock_day else 0
        for start, bps in sorted(self.shocks):
            if day >= start:
                level = bps
        return level


@dataclass(frozen=True, slots=True)
class HalSpec:
    daily_limit_g: int
    slope_bps: int
    # Grams the Hal buys each day from holders outside the exchange (most produce goes there): they
    # use its quota before the bots and lower its price for them.
    background_g: int = 0


@dataclass(frozen=True, slots=True)
class LotSpec:
    lot_id: int
    crop_id: int
    grade: int
    start_day: int  # the lot's book opens this day
    expiry_day: int
    endowment: dict[str, int] = field(default_factory=dict)  # holder -> grams at the start


@dataclass(frozen=True, slots=True)
class SandboxConfig:
    days: int
    lots: tuple[LotSpec, ...]
    prices: dict[tuple[int, int], PricePath]
    hal: dict[tuple[int, int], HalSpec] = field(default_factory=dict)  # products the Hal buys
    hal_budget_wei: int = 10**6 * SIM
    rounds_per_day: int = 12
    fee_bps: int = 100
    settle_delay_rounds: int = 1  # the earliest a fill settles: this many rounds after its match
    # The operator's capacity: at most this many batches of `settle_batch_size` fills a round
    # (None: no limit, every due fill settles). Beyond it fills queue, first matched first settled.
    settle_batches_per_round: int | None = None
    settle_batch_size: int = 50
    # Days the operator settles nothing (M7.6.4 outage): (first day, number of days).
    operator_outages: tuple[tuple[int, int], ...] = ()
    forecast_days: int = 0  # > 0: an oracle forecast of the reference this many days ahead
    start_day: int = 0  # the first day's number (a chain's SimClock day, to mirror it); prices and
    # shocks count days from here
    strict: bool = False  # check every decision against `limits.violations` and stop at a breach


@dataclass(frozen=True, slots=True)
class BotEntry:
    name: str
    strategy: Strategy
    sim_wei: int  # SIM at the start
    consumes: bool = False  # what it holds counts as consumed, not spoiled


# ---------------------------------------------------------------------------- the state


@dataclass(slots=True)
class _Order:
    order_hash: str
    trader: str
    lot_id: int
    side: int
    price: int
    amount: int
    valid_until: int
    post_only: bool
    seq: int
    remaining: int
    status: str = "open"  # open | filled | cancelled | expired | stale


@dataclass(slots=True)
class Fill:
    fill_id: int
    day: int
    round: int
    lot_id: int
    maker: str  # order hashes
    taker: str
    buyer: str
    seller: str
    maker_side: int
    amount: int
    price: int
    fee: int
    due_round: int
    status: str = "matched"  # matched | settled | busted


@dataclass(slots=True)
class Rejection:
    day: int
    round: int
    trader: str
    code: str


@dataclass(slots=True)
class Event:
    """What happened to an action, in order: the replay log of the fidelity test."""

    day: int
    round: int
    trader: str
    kind: str  # place | cancel | hal
    detail: dict[str, Any]
    outcome: str  # accepted | a reject code | ok


@dataclass(slots=True)
class _Account:
    sim: int
    lots: dict[int, int] = field(default_factory=dict)
    bought: dict[int, tuple[int, int]] = field(default_factory=dict)  # lot -> (grams, SIM) settled buys


class SandboxError(RuntimeError):
    pass


class Sandbox:
    def __init__(self, config: SandboxConfig, bots: Iterable[BotEntry], *, seed: int) -> None:
        self.config = config
        self.bots = list(bots)
        names = [b.name for b in self.bots]
        if len(set(names)) != len(names):
            raise SandboxError("bot names must be unique")
        self.rng = np.random.Generator(np.random.PCG64(seed))
        self.day = config.start_day
        self.round = 0  # global round counter
        self.accounts: dict[str, _Account] = {b.name: _Account(b.sim_wei) for b in self.bots}
        self.consumers = {b.name for b in self.bots if b.consumes}
        self.treasury = 0
        self.hal_budget = config.hal_budget_wei
        self.hal_bought: dict[tuple[int, int], int] = {k: h.background_g for k, h in config.hal.items()}
        self.hal_burned: dict[int, int] = {}
        self.hal_paid = 0
        self.orders: dict[str, _Order] = {}
        self.books: dict[int, dict[int, list[str]]] = {lot.lot_id: {BUY: [], SELL: []} for lot in config.lots}
        self.fills: list[Fill] = []
        self.rejections: list[Rejection] = []
        self.events: list[Event] = []
        self.trades: dict[int, list[int]] = {lot.lot_id: [] for lot in config.lots}
        self.lots = {lot.lot_id: lot for lot in config.lots}
        self._seq = 0
        self.tape = Tape("round", float(self.round), float(self.round))
        self._snapped: set[int] = set()  # lots whose book the tape has seen open
        self.max_queue = 0  # the most fills waiting for the operator at once
        self.day_rounds: dict[int, int] = {self.day: self.round}  # day -> its first round
        self.initial_sim = sum(a.sim for a in self.accounts.values()) + self.hal_budget
        self.endowed: dict[int, int] = {}
        for lot in config.lots:
            for holder, grams in lot.endowment.items():
                if holder not in self.accounts:
                    self.accounts[holder] = _Account(0)
                acct = self.accounts[holder]
                acct.lots[lot.lot_id] = acct.lots.get(lot.lot_id, 0) + grams
                self.endowed[lot.lot_id] = self.endowed.get(lot.lot_id, 0) + grams
        self.paths = {
            key: self._path(p, config.days + max(config.forecast_days, 0) + 1)
            for key, p in config.prices.items()
        }
        self.start_value = {name: self.value_of(name) for name in self.accounts}

    def fund(self, name: str, sim_wei: int) -> None:
        """Gives an account (a bot's or a hand-driven one) SIM from outside, like a mint."""
        self.accounts.setdefault(name, _Account(0)).sim += sim_wei
        self.initial_sim += sim_wei
        self.start_value.setdefault(name, 0)
        self.start_value[name] += sim_wei

    # ------------------------------------------------------------------ prices

    def _path(self, p: PricePath, days: int) -> list[int]:
        prices: list[int] = []
        price = float(p.start_wei)
        for d in range(days):
            if p.kind == "series" and p.series:
                base = float(p.series[min(d, len(p.series) - 1)])
            else:
                if p.kind == "walk" and d > 0:
                    price *= math.exp(float(self.rng.normal(0.0, p.sigma_bps / BPS)))
                base = price
            prices.append(max(PRICE_TICK, floor_tick(int(base) * (BPS + p.level_bps(d)) // BPS)))
        return prices

    def ref(self, crop_id: int, grade: int, day: int | None = None) -> int:
        path = self.paths.get((crop_id, grade))
        if not path:
            return 0
        index = (self.day if day is None else day) - self.config.start_day
        return path[max(0, min(index, len(path) - 1))]

    # ------------------------------------------------------------------ views

    def _active(self, lot: LotSpec) -> bool:
        return lot.start_day <= self.day <= lot.expiry_day

    def _levels(self, lot_id: int, side: int) -> tuple[Level, ...]:
        out: list[Level] = []
        for h in self.books[lot_id][side]:
            o = self.orders[h]
            if out and out[-1].price_per_gram == o.price:
                out[-1] = Level(o.price, out[-1].grams + o.remaining)
            else:
                out.append(Level(o.price, o.remaining))
        return tuple(out)

    def market_view(self) -> MarketView:
        hal: dict[tuple[int, int], HalProduct] = {}
        for key, spec in self.config.hal.items():
            hal[key] = HalProduct(
                self.ref(*key), spec.daily_limit_g, spec.slope_bps, self.hal_bought.get(key, 0)
            )
        history = {
            key: tuple(
                (d, self.ref(*key, day=d))
                for d in range(max(self.config.start_day, self.day - HISTORY_DAYS + 1), self.day + 1)
            )
            for key, path in self.paths.items()
        }
        forecast: dict[tuple[int, int], int] = {}
        if self.config.forecast_days > 0:
            for key in self.paths:
                now, ahead = self.ref(*key), self.ref(*key, day=self.day + self.config.forecast_days)
                forecast[key] = (ahead - now) * BPS // now
        return MarketView(
            day=self.day,
            fee_bps=self.config.fee_bps,
            hal_budget=self.hal_budget,
            hal=hal,
            lots=tuple(
                LotMarket(
                    lot.lot_id,
                    lot.crop_id,
                    lot.grade,
                    lot.expiry_day,
                    True,
                    self._levels(lot.lot_id, BUY),
                    self._levels(lot.lot_id, SELL),
                    tuple(self.trades[lot.lot_id][-TRADES_KEPT:]),
                )
                for lot in sorted(self.config.lots, key=lambda x: x.lot_id)
                if self._active(lot)
            ),
            feed={key: self.ref(*key) for key in self.paths},
            history=history,
            forecast_bps=forecast,
        )

    def account_view(self, name: str) -> AccountView:
        acct = self.accounts[name]
        return AccountView(
            trader=name,
            sim_balance=acct.sim,
            sim_allowance=UNLIMITED,
            holdings={lot: g for lot, g in acct.lots.items() if g > 0 and self._active(self.lots[lot])},
            orders=tuple(
                OwnOrder(o.order_hash, o.lot_id, o.side, o.price, o.remaining, o.valid_until)
                for o in self._open_orders(name)
            ),
            pending=tuple(self._pending(name)),
            cost_basis={lot: paid // grams for lot, (grams, paid) in acct.bought.items() if grams},
        )

    def _open_orders(self, trader: str) -> list[_Order]:
        return sorted(
            (o for o in self.orders.values() if o.trader == trader and o.status == "open"),
            key=lambda o: o.seq,
        )

    def _pending(self, trader: str) -> list[PendingFill]:
        out: list[PendingFill] = []
        for f in self.fills:
            if f.status != "matched":
                continue
            if f.buyer == trader:
                fee = f.fee if f.maker_side == SELL else 0
                out.append(PendingFill(f.lot_id, BUY, f.amount, f.amount * f.price + fee))
            elif f.seller == trader:
                out.append(PendingFill(f.lot_id, SELL, f.amount, 0))
        return out

    # ------------------------------------------------------------------ the book

    def place(
        self, trader: str, lot_id: int, side: int, price: int, amount: int, valid_until: int, post_only: bool
    ) -> str:
        """Places an order as the API and the engine would; returns the order hash or a reject code
        prefixed with "!"."""
        detail = {
            "lot": lot_id,
            "side": side,
            "price": price,
            "amount": amount,
            "valid_until": valid_until,
            "post_only": post_only,
        }
        code = self._check(trader, lot_id, side, price, amount, valid_until, post_only)
        if code:
            self.rejections.append(Rejection(self.day, self.round, trader, code))
            self.events.append(Event(self.day, self.round, trader, "place", detail, code))
            self.tape.rejected += 1
            return "!" + code
        self._seq += 1
        h = f"o{self._seq}"
        o = _Order(h, trader, lot_id, side, price, amount, valid_until, post_only, self._seq, amount)
        self.orders[h] = o
        self.events.append(Event(self.day, self.round, trader, "place", {**detail, "hash": h}, "accepted"))
        self.tape.placed += 1
        bid, ask = self._best(lot_id, BUY), self._best(lot_id, SELL)
        arrival = (bid.price if bid else None, ask.price if ask else None)
        fills_before = len(self.fills)
        self._match(o, arrival)
        if o.status == "open" and o.remaining > 0:
            self._rest(o)
        mine = self.fills[fills_before:]
        if mine:
            lot = self.lots[lot_id]
            self.tape.takers.append(
                TakerOrder(
                    float(self.round),
                    self._seq,
                    lot_id,
                    (lot.crop_id, lot.grade),
                    trader,
                    side,
                    price,
                    amount,
                    sum(f.amount for f in mine),
                    sum(f.amount * f.price for f in mine),
                    arrival[0],
                    arrival[1],
                    self.ref(lot.crop_id, lot.grade),
                )
            )
        self._snap(lot_id)
        return h

    def _check(
        self, trader: str, lot_id: int, side: int, price: int, amount: int, valid_until: int, post_only: bool
    ) -> str:
        # The engine's checks first (in its order), then the API's balance checks.
        if price <= 0 or price % PRICE_TICK:
            return "invalid_price_tick"
        if amount < MIN_ORDER_GRAMS:
            return "order_too_small"
        if valid_until < self.day:
            return "order_expired"
        lot = self.lots.get(lot_id)
        if lot is None:
            return "unknown_lot"
        if not self._active(lot):
            return "lot_not_active"
        if post_only:
            best = self._best(lot_id, SELL if side == BUY else BUY)
            if best is not None and (price >= best.price if side == BUY else price <= best.price):
                return "post_only_would_cross"
        acct = self.accounts[trader]
        if side == SELL:
            committed = sum(
                o.remaining for o in self._open_orders(trader) if o.side == SELL and o.lot_id == lot_id
            )
            committed += sum(
                f.amount
                for f in self.fills
                if f.status == "matched" and f.seller == trader and f.lot_id == lot_id
            )
            if acct.lots.get(lot_id, 0) < committed + amount:
                return "insufficient_lot_balance"
            return ""
        notional = (
            sum(o.remaining * o.price for o in self._open_orders(trader) if o.side == BUY) + amount * price
        )
        need = buy_cost(notional, self.config.fee_bps) + sum(
            p.cost for p in self._pending(trader) if p.side == BUY
        )
        if acct.sim < need:
            return "insufficient_sim"
        return ""

    def _best(self, lot_id: int, side: int) -> _Order | None:
        book = self.books[lot_id][side]
        return self.orders[book[0]] if book else None

    def _rest(self, o: _Order) -> None:
        book = self.books[o.lot_id][o.side]
        key = (lambda x: (-x.price, x.seq)) if o.side == BUY else (lambda x: (x.price, x.seq))
        book.append(o.order_hash)
        book.sort(key=lambda h: key(self.orders[h]))

    def _unbook(self, o: _Order) -> None:
        book = self.books[o.lot_id][o.side]
        if o.order_hash in book:
            book.remove(o.order_hash)

    def _match(self, taker: _Order, arrival: tuple[int | None, int | None] = (None, None)) -> None:
        other = SELL if taker.side == BUY else BUY
        while taker.status == "open" and taker.remaining > 0:
            maker = self._best(taker.lot_id, other)
            if maker is None:
                return
            crosses = taker.price >= maker.price if taker.side == BUY else taker.price <= maker.price
            if not crosses:
                return
            if maker.trader == taker.trader:
                taker.status = "cancelled"  # self-trade: the taker's remainder is cancelled
                return
            amount = min(maker.remaining, taker.remaining)
            maker.remaining -= amount
            taker.remaining -= amount
            if maker.remaining == 0:
                maker.status = "filled"
                self._unbook(maker)
            if taker.remaining == 0:
                taker.status = "filled"
            buyer, seller = (
                (taker.trader, maker.trader) if taker.side == BUY else (maker.trader, taker.trader)
            )
            self.fills.append(
                Fill(
                    len(self.fills),
                    self.day,
                    self.round,
                    taker.lot_id,
                    maker.order_hash,
                    taker.order_hash,
                    buyer,
                    seller,
                    maker.side,
                    amount,
                    maker.price,
                    taker_fee(maker.price, amount, self.config.fee_bps),
                    self.round + self.config.settle_delay_rounds,
                )
            )
            lot = self.lots[taker.lot_id]
            self.tape.trades.append(
                Trade(
                    float(self.round),
                    self._seq,
                    len(self.fills) - 1,
                    taker.lot_id,
                    (lot.crop_id, lot.grade),
                    self.day,
                    taker.side,
                    maker.price,
                    amount,
                    maker.trader,
                    taker.trader,
                    arrival[0],
                    arrival[1],
                    self.ref(lot.crop_id, lot.grade),
                )
            )

    def cancel(self, trader: str, order_hash: str) -> str:
        o = self.orders.get(order_hash)
        if o is None or o.trader != trader or o.status != "open":
            outcome = "not_open"
        else:
            o.status = "cancelled"
            self._unbook(o)
            outcome = "ok"
            self.tape.cancelled += 1
            self._snap(o.lot_id)
        self.events.append(Event(self.day, self.round, trader, "cancel", {"hash": order_hash}, outcome))
        return outcome

    # ------------------------------------------------------------------ settlement and the Hal

    def operator_down(self) -> bool:
        return any(start <= self.day < start + days for start, days in self.config.operator_outages)

    def _settle_due(self) -> None:
        due = [f for f in self.fills if f.status == "matched" and f.due_round <= self.round]
        self.max_queue = max(self.max_queue, len(due))
        if self.operator_down():
            return
        cap = self.config.settle_batches_per_round
        if cap is not None:
            due = due[: cap * self.config.settle_batch_size]
        for f in due:
            buyer, seller = self.accounts[f.buyer], self.accounts[f.seller]
            total = f.price * f.amount
            taker_buys = f.maker_side == SELL
            pays = total + f.fee if taker_buys else total
            gets = total if taker_buys else total - f.fee
            if seller.lots.get(f.lot_id, 0) < f.amount or buyer.sim < pays:
                f.status = "busted"
                culprit = f.seller if seller.lots.get(f.lot_id, 0) < f.amount else f.buyer
                for h in (f.maker, f.taker):
                    o = self.orders[h]
                    if o.trader == culprit and o.status == "open":
                        o.status = "stale"
                        self._unbook(o)
                        self._snap(o.lot_id)
                self._settled(f)
                continue
            buyer.sim -= pays
            seller.sim += gets
            self.treasury += f.fee
            seller.lots[f.lot_id] -= f.amount
            buyer.lots[f.lot_id] = buyer.lots.get(f.lot_id, 0) + f.amount
            grams, paid = buyer.bought.get(f.lot_id, (0, 0))
            buyer.bought[f.lot_id] = (grams + f.amount, paid + total)
            f.status = "settled"
            self.trades[f.lot_id].append(f.price)
            self._settled(f)

    def _settled(self, f: Fill) -> None:
        lot = self.lots[f.lot_id]
        t = float(self.round)
        product = (lot.crop_id, lot.grade)
        self.tape.settlements.append(
            Settlement(f.fill_id, f.lot_id, product, float(f.round), float(f.round), t, t, f.status)
        )

    def sell_to_hal(self, trader: str, lot_id: int, grams: int, min_price: int) -> str:
        lot = self.lots[lot_id]
        key = (lot.crop_id, lot.grade)
        spec = self.config.hal.get(key)
        acct = self.accounts[trader]
        outcome = "ok"
        if spec is None:
            outcome = "ProductNotConfigured"
        elif not self._active(lot):
            outcome = "LotNotActive"
        elif grams <= 0 or acct.lots.get(lot_id, 0) < grams:
            outcome = "ERC1155InsufficientBalance"
        else:
            product = HalProduct(
                self.ref(*key), spec.daily_limit_g, spec.slope_bps, self.hal_bought.get(key, 0)
            )
            if grams > product.room_g:
                outcome = "DailyLimitExceeded"
            else:
                total = hal_total(product, grams, UNLIMITED)
                assert total is not None
                if total < min_price * grams:
                    outcome = "PriceBelowMin"
                elif total > self.hal_budget:
                    outcome = "BudgetExceeded"
                else:
                    acct.lots[lot_id] -= grams
                    acct.sim += total
                    self.hal_budget -= total
                    self.hal_paid += total
                    self.hal_bought[key] = self.hal_bought.get(key, 0) + grams
                    self.hal_burned[lot_id] = self.hal_burned.get(lot_id, 0) + grams
        self.events.append(
            Event(
                self.day,
                self.round,
                trader,
                "hal",
                {"lot": lot_id, "grams": grams, "min": min_price},
                outcome,
            )
        )
        if outcome != "ok":
            self.rejections.append(Rejection(self.day, self.round, trader, f"hal:{outcome}"))
        return outcome

    # ------------------------------------------------------------------ the tape

    def _snap(self, lot_id: int, *, open_: bool = True) -> None:
        """Records the lot's book as it is now (M7.6.3)."""
        lot = self.lots[lot_id]

        def side(s: int) -> tuple[BookOrder, ...]:
            return tuple(
                BookOrder(self.orders[h].price, self.orders[h].remaining, self.orders[h].trader)
                for h in self.books[lot_id][s]
            )

        self.tape.books.append(
            BookState(
                float(self.round),
                len(self.tape.books),
                lot_id,
                (lot.crop_id, lot.grade),
                side(BUY) if open_ else (),
                side(SELL) if open_ else (),
                self.ref(lot.crop_id, lot.grade),
                open_,
            )
        )
        if open_:
            self._snapped.add(lot_id)
        else:
            self._snapped.discard(lot_id)

    def _snap_openings(self) -> None:
        for lot in sorted(self.lots.values(), key=lambda x: x.lot_id):
            if self._active(lot) and lot.lot_id not in self._snapped:
                self._snap(lot.lot_id)

    def tape_now(self) -> Tape:
        """The tape so far (a copy): the last book states last until now; fills not settled yet
        are listed as matched."""
        waiting = [
            Settlement(
                f.fill_id,
                f.lot_id,
                (self.lots[f.lot_id].crop_id, self.lots[f.lot_id].grade),
                float(f.round),
                float(f.round),
                None,
                None,
                "matched",
            )
            for f in self.fills
            if f.status == "matched"
        ]
        return Tape(
            self.tape.unit,
            self.tape.start_t,
            float(self.round),
            list(self.tape.books),
            list(self.tape.trades),
            list(self.tape.takers),
            list(self.tape.settlements) + waiting,
            self.tape.placed,
            self.tape.cancelled,
            self.tape.rejected,
        )

    # ------------------------------------------------------------------ the clock

    def run_round(self) -> None:
        self._snap_openings()
        market = self.market_view()
        n = len(self.bots)
        order = self.bots[self.round % n :] + self.bots[: self.round % n] if n else []
        for bot in order:
            view = self.market_view() if bot is not order[0] else market
            account = self.account_view(bot.name)
            decision = bot.strategy.decide(view, account)
            if self.config.strict:
                from citrus.bots.limits import violations

                wrong = violations(bot.strategy, view, account, decision)
                if wrong:
                    raise SandboxError(f"day {self.day} round {self.round}, {bot.name}: {'; '.join(wrong)}")
            a = decision.actions
            for h in a.cancel:
                self.cancel(bot.name, h)
            for q in a.place:
                self.place(
                    bot.name, q.lot_id, q.side, q.price_per_gram, q.amount, q.valid_until_day, q.post_only
                )
            for s in a.hal_sales:
                self.sell_to_hal(bot.name, s.lot_id, s.grams, s.min_price_per_gram)
        self.round += 1
        self._settle_due()
        self.check_conservation()

    def advance_day(self) -> None:
        # Unsettled fills settle before the day turns (the operator is faster than a day).
        self.round += self.config.settle_delay_rounds
        self._settle_due()
        self.day += 1
        self.day_rounds[self.day] = self.round
        self.hal_bought = {k: h.background_g for k, h in self.config.hal.items()}
        touched: set[int] = set()
        for o in self.orders.values():
            if o.status != "open":
                continue
            lot = self.lots[o.lot_id]
            if lot.expiry_day < self.day or o.valid_until < self.day:
                o.status = "expired"
                self._unbook(o)
                touched.add(o.lot_id)
        for lot_id in sorted(touched | self._snapped):
            lot = self.lots[lot_id]
            if lot.expiry_day < self.day:
                if lot_id in self._snapped:
                    self._snap(lot_id, open_=False)
            elif lot_id in touched:
                self._snap(lot_id)

    def run(self, days: int | None = None) -> SandboxResult:
        for _ in range(self.config.days if days is None else days):
            for _ in range(self.config.rounds_per_day):
                self.run_round()
            self.advance_day()
        return self.result()

    # ------------------------------------------------------------------ checks and results

    def check_conservation(self) -> None:
        sim = sum(a.sim for a in self.accounts.values()) + self.treasury + self.hal_budget
        if sim != self.initial_sim:
            raise SandboxError(f"SIM not conserved: {sim} != {self.initial_sim}")
        for lot_id, grams in self.endowed.items():
            held = sum(a.lots.get(lot_id, 0) for a in self.accounts.values()) + self.hal_burned.get(lot_id, 0)
            if held != grams:
                raise SandboxError(f"lot {lot_id}: grams not conserved: {held} != {grams}")
        for name, a in self.accounts.items():
            if a.sim < 0 or any(g < 0 for g in a.lots.values()):
                raise SandboxError(f"{name}: negative balance")

    def value_of(self, name: str) -> int:
        """SIM plus produce of active lots marked at the reference price."""
        a = self.accounts[name]
        value = a.sim
        for lot_id, grams in a.lots.items():
            lot = self.lots[lot_id]
            if lot.expiry_day >= self.day:
                value += grams * self.ref(lot.crop_id, lot.grade)
        return value

    def metrics(self, **kwargs: Any) -> dict[str, Any]:
        """The market quality measures of the run so far (M7.6.3): horizons of one round and one
        day; the market maker's presence when a bot is named "mm"."""
        from citrus.exchange.metrics.report import measure

        options: dict[str, Any] = {"horizons": (1, self.config.rounds_per_day)}
        if any(b.name == "mm" for b in self.bots):
            options["participant"] = "mm"
        return measure(self.tape_now(), **{**options, **kwargs})

    def result(self) -> SandboxResult:
        consumed = spoiled = 0
        for name, a in self.accounts.items():
            for lot_id, grams in a.lots.items():
                if self.lots[lot_id].expiry_day < self.day:
                    if name in self.consumers:
                        consumed += grams
                    else:
                        spoiled += grams
        settled = [f for f in self.fills if f.status == "settled"]
        return SandboxResult(
            days=self.day,
            fills=list(self.fills),
            settled=len(settled),
            busted=sum(1 for f in self.fills if f.status == "busted"),
            volume_g=sum(f.amount for f in settled),
            rejections=list(self.rejections),
            pnl={
                name: self.value_of(name) - self.start_value[name]
                for name in self.accounts
                if name not in self.consumers
            },
            bought={
                name: (
                    sum(f.amount for f in settled if f.buyer == name),
                    sum(f.amount * f.price for f in settled if f.buyer == name),
                )
                for name in sorted(self.consumers)
            },
            consumed_g=consumed,
            spoiled_g=spoiled,
            hal_g=sum(self.hal_burned.values()),
            fees_wei=self.treasury,
            log_hash=self.log_hash(),
        )

    def log_hash(self) -> str:
        rows = [
            [f.day, f.round, f.lot_id, f.buyer, f.seller, f.maker_side, f.amount, str(f.price), f.status]
            for f in self.fills
        ]
        rows += [[e.day, e.round, e.trader, e.kind, e.outcome] for e in self.events]
        return "0x" + hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class SandboxResult:
    days: int
    fills: list[Fill]
    settled: int
    busted: int
    volume_g: int
    rejections: list[Rejection]
    pnl: dict[str, int]  # traders and the market maker: value now (marked at the reference) - at the start
    bought: dict[str, tuple[int, int]]  # consumers: (grams bought, SIM paid without fees)
    consumed_g: int
    spoiled_g: int
    hal_g: int
    fees_wei: int
    log_hash: str

    def summary(self) -> dict[str, Any]:
        prices = [f.price for f in self.fills if f.status == "settled"]
        return {
            "days": self.days,
            "trades": self.settled,
            "busted": self.busted,
            "volume_kg": self.volume_g / KG,
            "avg_price_sim_per_kg": (sum(prices) / len(prices) * KG / SIM) if prices else None,
            "rejections": len(self.rejections),
            "to_hal_kg": self.hal_g / KG,
            "consumed_kg": self.consumed_g / KG,
            "spoiled_kg": self.spoiled_g / KG,
            "fees_sim": self.fees_wei / SIM,
            "pnl_sim": {k: v / SIM for k, v in sorted(self.pnl.items())},
            "consumers": {
                k: {"bought_kg": g / KG, "avg_price_sim_per_kg": (paid / g * KG / SIM) if g else None}
                for k, (g, paid) in sorted(self.bought.items())
            },
            "log_hash": self.log_hash,
        }


# ---------------------------------------------------------------------------- from a config file


def parse_sandbox(raw: dict[str, Any], *, seed: int | None = None, days: int | None = None) -> Sandbox:
    """A sandbox from a YAML mapping: `market:` (products, lots, clock) and `bots:` (the fleet
    format; `account` is not needed here)."""
    from citrus.bots.fleet import make_strategy, parse_config

    market = raw.get("market") or {}
    prices: dict[tuple[int, int], PricePath] = {}
    hal: dict[tuple[int, int], HalSpec] = {}
    for p in market.get("products") or []:
        key = (int(p["crop"]), int(p.get("grade", 1)))
        start = round(float(p["price_sim_per_kg"]) * 100) * PRICE_TICK
        sigma = int(p.get("walk_sigma_bps", 0))
        prices[key] = PricePath(
            start_wei=start,
            kind="walk" if sigma else "constant",
            sigma_bps=sigma,
            shock_day=p.get("shock_day"),
            shock_bps=int(p.get("shock_bps", 0)),
            shocks=tuple((int(s["day"]), int(s["bps"])) for s in p.get("shocks") or []),
        )
        if p.get("hal"):
            hal[key] = HalSpec(
                int(p["hal"]["daily_limit_kg"]) * KG,
                int(p["hal"].get("slope_bps", 4_000)),
                int(p["hal"].get("background_kg", 0)) * KG,
            )
    lots = tuple(
        LotSpec(
            lot_id=int(lot["id"]),
            crop_id=int(lot["crop"]),
            grade=int(lot.get("grade", 1)),
            start_day=int(lot.get("start_day", 0)),
            expiry_day=int(lot["expiry_day"]),
            endowment={k: int(v) * KG for k, v in (lot.get("endowment_kg") or {}).items()},
        )
        for lot in market.get("lots") or []
    )
    config = SandboxConfig(
        days=int(days if days is not None else market.get("days", 30)),
        lots=lots,
        prices=prices,
        hal=hal,
        hal_budget_wei=int(market.get("hal_budget_sim", 1_000_000)) * SIM,
        rounds_per_day=int(market.get("rounds_per_day", 12)),
        fee_bps=int(market.get("fee_bps", 100)),
        settle_delay_rounds=int(market.get("settle_delay_rounds", 1)),
        settle_batches_per_round=(
            int(market["settle_batches_per_round"])
            if market.get("settle_batches_per_round") is not None
            else None
        ),
        settle_batch_size=int(market.get("settle_batch_size", 50)),
        operator_outages=tuple(
            (int(o["from_day"]), int(o["days"])) for o in market.get("operator_outages") or []
        ),
        forecast_days=int(market.get("forecast_days", 0)),
        strict=bool(market.get("strict", False)),
    )
    run_seed = int(raw.get("seed", 0)) if seed is None else seed
    fleet = parse_config({"seed": run_seed, "bots": expand_copies(raw.get("bots") or [])})
    bots = [
        BotEntry(spec.name, make_strategy(spec), spec.capital_wei, consumes=spec.kind == "consumer")
        for spec in fleet.bots
    ]
    return Sandbox(config, bots, seed=run_seed)


def expand_copies(bots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A bot entry with `copies: N` stands for N bots named `<name>-1`..`<name>-N` (accounts are
    labels in the sandbox: `<account>*100 + k`). Each copy gets its own seed by its position."""
    out: list[dict[str, Any]] = []
    for b in bots:
        n = int(b.get("copies", 1))
        rest = {k: v for k, v in b.items() if k != "copies"}
        if n <= 1:
            out.append(rest)
            continue
        for k in range(1, n + 1):
            out.append({**rest, "name": f"{b['name']}-{k}", "account": int(b["account"]) * 100 + k})
    return out
