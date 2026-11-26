"""The live tape (M7.6.3): the engine's log replayed into book states and trades, with the
operator's settlement times. The only reader of `engine_log` in the backend, and read-only: the
measures never decide anything.

`tape_from_log` is pure (rows in, tape out) and tested with hand-made events; `live_tape` reads the
rows from the database.

Times are the engine log's `logged_at` (the database's clock at insert) in seconds; when a row of
the window has none (rows from before M7.6.3), the tape counts events instead (`unit="event"`,
t = the log's seq) and has no settlement latency.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.db.models import EngineLog, HalProduct, Lot, PriceFeedReport, SpotFill
from citrus.exchange.metrics.tape import BookOrder, BookState, Product, Settlement, TakerOrder, Tape, Trade

BUY, SELL = 0, 1
UNSEEN = "unseen"  # a fill in the engine's log the operator has not pulled into `spot_fills` yet
COUNTED_CANCELS = ("user", "chain")  # self-trade and post-only cancels are the engine's, not a trader's


@dataclass(frozen=True, slots=True)
class LogRow:
    seq: int
    events: list[dict[str, Any]]
    logged_at: float | None  # seconds


@dataclass(frozen=True, slots=True)
class FillTimes:
    fill_id: int
    status: str
    seen_at: float | None
    sent_at: float | None
    settled_at: float | None


@dataclass(slots=True)
class _Order:
    order_hash: str
    lot_id: int
    side: int
    price: int
    amount: int
    remaining: int
    trader: str
    priority: int  # the engine's order seq: time priority


@dataclass(slots=True)
class _Taker:
    order: _Order
    arrival: tuple[int | None, int | None]
    filled: int = 0
    notional: int = 0


@dataclass(slots=True)
class _Replay:
    lots: Mapping[int, Product]
    refs: RefPrices
    orders: dict[str, _Order] = field(default_factory=dict)
    books: dict[int, dict[int, list[str]]] = field(default_factory=dict)
    open_lots: set[int] = field(default_factory=set)
    day: int = 0

    def best(self, lot_id: int, side: int) -> int | None:
        book = self.books.get(lot_id, {}).get(side, [])
        return self.orders[book[0]].price if book else None

    def rest(self, o: _Order) -> None:
        book = self.books.setdefault(o.lot_id, {BUY: [], SELL: []})[o.side]
        if o.order_hash not in book:
            book.append(o.order_hash)
        key = (lambda x: (-x.price, x.priority)) if o.side == BUY else (lambda x: (x.price, x.priority))
        book.sort(key=lambda h: key(self.orders[h]))

    def unbook(self, order_hash: str) -> None:
        o = self.orders.get(order_hash)
        if o is None:
            return
        book = self.books.get(o.lot_id, {}).get(o.side, [])
        if order_hash in book:
            book.remove(order_hash)

    def state(self, t: float, seq: int, lot_id: int) -> BookState:
        product = self.lots.get(lot_id, (0, 0))
        book = self.books.get(lot_id, {BUY: [], SELL: []})

        def side(s: int) -> tuple[BookOrder, ...]:
            return tuple(
                BookOrder(self.orders[h].price, self.orders[h].remaining, self.orders[h].trader)
                for h in book[s]
            )

        is_open = lot_id in self.open_lots
        return BookState(
            t,
            seq,
            lot_id,
            product,
            side(BUY) if is_open else (),
            side(SELL) if is_open else (),
            self.refs.at(product, self.day),
            is_open,
        )


class RefPrices:
    """The reference price of a product on a day: the feed's last report up to that day, else the
    Hal's current reference, else 0."""

    def __init__(self, feed: Iterable[tuple[Product, int, int]], hal: Mapping[Product, int]) -> None:
        self.feed: dict[Product, list[tuple[int, int]]] = {}
        for product, day, price in sorted(feed, key=lambda x: (x[0], x[1])):
            self.feed.setdefault(product, []).append((day, price))
        self.hal = dict(hal)

    def at(self, product: Product, day: int) -> int:
        price = 0
        for d, p in self.feed.get(product, []):
            if d <= day:
                price = p
        return price or self.hal.get(product, 0)


def tape_from_log(
    rows: list[LogRow],
    lots: Mapping[int, Product],
    refs: RefPrices,
    fills: Iterable[FillTimes] = (),
    *,
    since_day: int | None = None,
    now: float | None = None,
) -> Tape:
    """Replays the engine's log; records from the first row of `since_day` on (the books before
    it are rebuilt but not recorded)."""
    # The window's rows decide the unit: rows before it are replayed but not recorded.
    day, in_window = 0, []
    for r in sorted(rows, key=lambda r: r.seq):
        for e in r.events:
            if e["type"] == "day_advanced":
                day = int(e["day"])
        if since_day is None or day >= since_day:
            in_window.append(r)
    timed = all(r.logged_at is not None for r in in_window)
    unit = "second" if timed else "event"

    def t_of(r: LogRow) -> float:
        return float(r.logged_at) if timed and r.logged_at is not None else float(r.seq)

    rp = _Replay(lots, refs)
    tape = Tape(unit, 0.0, 0.0)
    recording = since_day is None
    fill_t: dict[int, float] = {}
    for row in sorted(rows, key=lambda r: r.seq):
        t = t_of(row)
        # The day first: it decides whether this row is in the window.
        for e in row.events:
            if e["type"] == "day_advanced":
                rp.day = int(e["day"])
        if not recording and since_day is not None and rp.day >= since_day:
            recording = True
            tape.start_t = t
            for lot_id in sorted(rp.open_lots):
                tape.books.append(rp.state(t, row.seq, lot_id))
        elif recording and not tape.books and not tape.trades:
            tape.start_t = t
        touched: set[int] = set()
        taker: _Taker | None = None
        for e in row.events:
            kind = e["type"]
            if kind == "lot_registered":
                lot_id = int(e["lot_id"])
                rp.open_lots.add(lot_id)
                rp.books.setdefault(lot_id, {BUY: [], SELL: []})
                touched.add(lot_id)
            elif kind == "lot_closed":
                lot_id = int(e["lot_id"])
                rp.open_lots.discard(lot_id)
                touched.add(lot_id)
            elif kind == "accepted":
                o = e["order"]
                order = _Order(
                    e["order_hash"],
                    int(o["lotId"]),
                    int(o["side"]),
                    int(o["pricePerGram"]),
                    int(o["amount"]),
                    int(o["amount"]),
                    str(o["trader"]).lower(),
                    int(e["seq"]),
                )
                rp.orders[order.order_hash] = order
                taker = _Taker(order, (rp.best(order.lot_id, BUY), rp.best(order.lot_id, SELL)))
                if recording:
                    tape.placed += 1
            elif kind == "filled":
                maker, taker_o = rp.orders.get(e["maker_hash"]), rp.orders.get(e["taker_hash"])
                amount, price, lot_id = int(e["amount"]), int(e["price_per_gram"]), int(e["lot_id"])
                arrival = (rp.best(lot_id, BUY), rp.best(lot_id, SELL))
                if taker is not None and taker.order.order_hash == e["taker_hash"]:
                    arrival = taker.arrival
                    taker.filled += amount
                    taker.notional += amount * price
                if maker is not None:
                    maker.remaining -= amount
                    if maker.remaining <= 0:
                        rp.unbook(maker.order_hash)
                if taker_o is not None:
                    taker_o.remaining -= amount
                fill_t[int(e["fill_id"])] = t
                touched.add(lot_id)
                if recording:
                    product = lots.get(lot_id, (0, 0))
                    maker_side = int(e["maker_side"])
                    tape.trades.append(
                        Trade(
                            t,
                            row.seq,
                            int(e["fill_id"]),
                            lot_id,
                            product,
                            rp.day,
                            SELL if maker_side == BUY else BUY,
                            price,
                            amount,
                            str(e["buyer"] if maker_side == BUY else e["seller"]).lower(),
                            str(e["seller"] if maker_side == BUY else e["buyer"]).lower(),
                            arrival[0],
                            arrival[1],
                            refs.at(product, rp.day),
                        )
                    )
            elif kind in ("rested", "restored"):
                o = rp.orders.get(e["order_hash"])
                if o is not None:
                    o.remaining = int(e["remaining"])
                    rp.rest(o)
                    touched.add(o.lot_id)
            elif kind in ("cancelled", "expired", "stale"):
                o = rp.orders.get(e["order_hash"])
                rp.unbook(e["order_hash"])
                if o is not None:
                    touched.add(o.lot_id)
                if recording and kind == "cancelled" and e.get("source") in COUNTED_CANCELS:
                    tape.cancelled += 1
        if taker is not None and taker.filled and recording:
            o = taker.order
            product = lots.get(o.lot_id, (0, 0))
            tape.takers.append(
                TakerOrder(
                    t,
                    row.seq,
                    o.lot_id,
                    product,
                    o.trader,
                    o.side,
                    o.price,
                    o.amount,
                    taker.filled,
                    taker.notional,
                    taker.arrival[0],
                    taker.arrival[1],
                    refs.at(product, rp.day),
                )
            )
        if recording:
            for lot_id in sorted(touched):
                tape.books.append(rp.state(t, row.seq, lot_id))
            tape.end_t = t
    if now is not None and timed:
        tape.end_t = max(tape.end_t, now)
    elif rows and recording:
        tape.end_t = max(tape.end_t, float(max(r.seq for r in rows)) + (0 if timed else 1))
    # The engine's fills are the set; the operator's rows only add their times. A fill the operator
    # has not pulled yet (it is down, or behind) waits too: `unseen` (M7 review).
    times = {f.fill_id: f for f in fills}
    for tr in tape.trades:
        f = times.get(tr.fill_id)
        tape.settlements.append(
            Settlement(
                tr.fill_id,
                tr.lot_id,
                tr.product,
                fill_t[tr.fill_id],
                f.seen_at if f is not None and timed else None,
                f.sent_at if f is not None and timed else None,
                f.settled_at if f is not None and timed else None,
                f.status if f is not None else UNSEEN,
            )
        )
    return tape


def _seconds(value: datetime | None) -> float | None:
    return value.timestamp() if value is not None else None


def live_tape(s: Session, *, since_day: int | None = None, now: datetime | None = None) -> Tape:
    """The tape of the live exchange from the database (engine log, operator fills, projections)."""
    rows = [
        LogRow(r.seq, list(r.events), _seconds(r.logged_at))
        for r in s.scalars(select(EngineLog).order_by(EngineLog.seq))
    ]
    lots = {int(lot.lot_id): (int(lot.crop_id), int(lot.grade)) for lot in s.scalars(select(Lot))}
    refs = RefPrices(
        (
            ((int(r.crop_id), int(r.grade)), int(r.day), int(r.price_per_gram))
            for r in s.scalars(select(PriceFeedReport))
        ),
        {(int(h.crop_id), int(h.grade)): int(h.ref_price_per_gram) for h in s.scalars(select(HalProduct))},
    )
    fills = [
        FillTimes(int(f.fill_id), f.status, _seconds(f.seen_at), _seconds(f.sent_at), _seconds(f.settled_at))
        for f in s.scalars(select(SpotFill))
    ]
    return tape_from_log(rows, lots, refs, fills, since_day=since_day, now=_seconds(now))


HORIZONS = {"second": (30.0, 300.0), "event": (1.0, 10.0), "round": (1.0, 12.0)}
MARKET_MAKER_KEY = "market_maker"  # the scenario actor whose quoting presence is measured


def market_maker_address(s: Session) -> str | None:
    from citrus.db.models import Actor

    # By its kind (M8.6), else by the key older seeds gave it.
    actor = s.scalar(select(Actor).where(Actor.kind == MARKET_MAKER_KEY).order_by(Actor.anvil_index).limit(1))
    actor = actor or s.scalar(select(Actor).where(Actor.key == MARKET_MAKER_KEY))
    return actor.address.lower() if actor else None


def live_quality(
    s: Session, *, today: int, days: int | None = 7, now: datetime | None = None, max_spread_bps: int = 500
) -> tuple[Tape, dict[str, Any]]:
    """The measures of the last `days` sim days (all of the log when None), with the horizons of
    the tape's unit and the market maker's presence when the scenario names one."""
    from citrus.exchange.metrics.report import measure

    since = None if days is None else max(0, today - days + 1)
    tape = live_tape(s, since_day=since, now=now)
    options: dict[str, Any] = {"horizons": HORIZONS[tape.unit], "max_spread_bps": max_spread_bps}
    mm = market_maker_address(s)
    if mm:
        options["participant"] = mm
    out = measure(tape, **options)
    out["since_day"] = since
    out["today"] = today
    out["horizons"] = list(HORIZONS[tape.unit])
    out["participant"] = mm
    return tape, out


def trades_from_log(rows: Iterable[LogRow], lots: Mapping[int, Product], statuses: Mapping[int, str]) -> Tape:
    """Only the trades of the engine's log, without the books (M8.1: the terminal's market data
    needs the matches, not the measures). The same trades as `tape_from_log`, without the arrival
    prices and references; t is the log's seq. A fill's settlement carries its `spot_fills` status
    (none when the operator has not pulled it)."""
    tape = Tape("event", 0.0, 0.0)
    day = 0
    for row in sorted(rows, key=lambda r: r.seq):
        for e in row.events:
            kind = e["type"]
            if kind == "day_advanced":
                day = int(e["day"])
            elif kind == "filled":
                lot_id, fill_id, maker_side = int(e["lot_id"]), int(e["fill_id"]), int(e["maker_side"])
                product = lots.get(lot_id, (0, 0))
                tape.trades.append(
                    Trade(
                        float(row.seq),
                        row.seq,
                        fill_id,
                        lot_id,
                        product,
                        day,
                        SELL if maker_side == BUY else BUY,
                        int(e["price_per_gram"]),
                        int(e["amount"]),
                        str(e["buyer"] if maker_side == BUY else e["seller"]).lower(),
                        str(e["seller"] if maker_side == BUY else e["buyer"]).lower(),
                        None,
                        None,
                    )
                )
                # The same set as `tape_from_log`: a fill the operator has not pulled waits (`unseen`).
                status = statuses.get(fill_id, UNSEEN)
                tape.settlements.append(
                    Settlement(fill_id, lot_id, product, float(row.seq), None, None, None, status)
                )
        tape.end_t = float(row.seq)
    return tape


def live_trades(s: Session) -> Tape:
    """`trades_from_log` over the database: the engine's log and the operator's fill statuses."""
    log = s.execute(select(EngineLog.seq, EngineLog.events))
    rows = [LogRow(int(seq), list(events), None) for seq, events in log]
    lots = {int(lot.lot_id): (int(lot.crop_id), int(lot.grade)) for lot in s.scalars(select(Lot))}
    statuses = {int(fid): str(st) for fid, st in s.execute(select(SpotFill.fill_id, SpotFill.status))}
    return trades_from_log(rows, lots, statuses)
