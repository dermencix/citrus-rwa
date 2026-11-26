"""A market's tape (M7.6.3): what happened, in order, in a form every measure reads. Pure.

A tape is built by an adapter: from the sandbox as it runs (`citrus/bots/sandbox.py`), or from the
engine's log and the operator's fills on the live stack (`live.py`). Times are in the tape's unit:
sandbox rounds, wall-clock seconds, or event numbers when there is no clock.

Prices are SIM-wei per gram and amounts grams, as everywhere; measures turn them into bps, kg and
seconds.
"""

from dataclasses import dataclass, field

Product = tuple[int, int]  # (crop id, grade)


@dataclass(frozen=True, slots=True)
class BookOrder:
    price: int
    remaining: int
    trader: str


@dataclass(frozen=True, slots=True)
class BookState:
    """A lot's book just after a change. `open` is False once the lot's book is closed."""

    t: float
    seq: int
    lot_id: int
    product: Product
    bids: tuple[BookOrder, ...]  # best first (price, then time)
    asks: tuple[BookOrder, ...]
    ref: int = 0  # the reference price (wei/g) at the time; 0 if unknown
    open: bool = True

    @property
    def best_bid(self) -> int | None:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> int | None:
        return self.asks[0].price if self.asks else None

    @property
    def mid(self) -> float | None:
        if not self.bids or not self.asks:
            return None
        return (self.bids[0].price + self.asks[0].price) / 2


@dataclass(frozen=True, slots=True)
class Trade:
    t: float
    seq: int
    fill_id: int
    lot_id: int
    product: Product
    day: int
    taker_side: int  # 0 = the taker bought, 1 = it sold
    price: int
    amount: int
    maker: str  # traders
    taker: str
    arrival_bid: int | None  # the best prices just before the taker order arrived
    arrival_ask: int | None
    ref: int = 0


@dataclass(frozen=True, slots=True)
class TakerOrder:
    """An order that traded on arrival (some or all of it)."""

    t: float
    seq: int
    lot_id: int
    product: Product
    trader: str
    side: int
    limit: int
    amount: int
    filled: int
    notional: int  # sum of price * grams of its fills
    arrival_bid: int | None
    arrival_ask: int | None
    ref: int = 0


@dataclass(frozen=True, slots=True)
class Settlement:
    fill_id: int
    lot_id: int
    product: Product
    t_match: float
    t_seen: float | None  # the operator saw the fill
    t_sent: float | None  # its batch was sent
    t_settled: float | None  # settled or busted on chain
    status: str  # settled | busted | matched | sending | unseen (not pulled by the operator yet)


@dataclass(slots=True)
class Tape:
    unit: str  # round | second | event
    start_t: float
    end_t: float  # the end of the observed window: the last state lasts until here
    books: list[BookState] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    takers: list[TakerOrder] = field(default_factory=list)
    settlements: list[Settlement] = field(default_factory=list)
    placed: int = 0  # orders accepted
    cancelled: int = 0  # orders cancelled by their trader
    rejected: int = 0  # orders refused

    def lots(self) -> list[int]:
        return sorted({b.lot_id for b in self.books} | {t.lot_id for t in self.trades})

    def products(self) -> list[Product]:
        return sorted({b.product for b in self.books} | {t.product for t in self.trades})

    def window(self, t0: float, t1: float) -> Tape:
        """The part of the tape from t0 to t1: each lot's book as it stood at t0 (re-timed to t0)
        and every change, trade, taker order and settlement (by its match) within. Order counts
        are not kept per time and are 0."""
        books: list[BookState] = []
        last: dict[int, BookState] = {}
        for b in sorted(self.books, key=lambda s: (s.t, s.seq)):
            if b.t <= t0:
                last[b.lot_id] = b
            elif b.t <= t1:
                books.append(b)
        carried = [
            BookState(t0, b.seq, b.lot_id, b.product, b.bids, b.asks, b.ref, b.open)
            for _, b in sorted(last.items())
        ]
        return Tape(
            self.unit,
            t0,
            t1,
            carried + books,
            [t for t in self.trades if t0 <= t.t <= t1],
            [o for o in self.takers if t0 <= o.t <= t1],
            [s for s in self.settlements if t0 <= s.t_match <= t1],
        )

    def product_of(self, lot_id: int) -> Product | None:
        for b in self.books:
            if b.lot_id == lot_id:
                return b.product
        for t in self.trades:
            if t.lot_id == lot_id:
                return t.product
        return None
