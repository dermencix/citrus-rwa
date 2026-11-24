"""Market data of the trading terminal (M8.1, ADR-0012). Pure.

From a tape's trades (the engine's log replayed by `metrics.live.tape_from_log`, or a sandbox run):

* trade rows: every match in engine order, settled or pending; busted fills are left out;
* candles of a lot or a product (crop, grade, marketing year) by sim day, week or month;
* the product index: per product and period, the volume-weighted average price of all its lots.

Time is the sim calendar, not the wall clock: the engine has no clock and a simulated day lasts
seconds. A week runs Monday to Sunday and a month is a calendar month of `start + day`; a period
never starts before day 0. Without a start date, weeks and months are blocks of 7 and 30 sim days.
A period without a trade has no candle (no made-up OHLC).

Prices are SIM-wei per gram and amounts grams; the VWAP is rounded down.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from citrus.exchange.metrics.tape import Tape
from citrus.exchange.order import BUY

INTERVALS = ("day", "week", "month")
SETTLED = "settled"
PENDING = "pending"  # matched in the engine, not settled on chain yet

ProductKey = tuple[int, int, int | None]  # (crop id, grade, marketing year)


@dataclass(frozen=True, slots=True)
class TradeRow:
    fill_id: int
    lot_id: int
    crop_id: int
    grade: int
    marketing_year: int | None
    day: int
    seq: int  # the engine log row it was matched in
    price: int
    amount: int
    taker_side: int  # 0 = the taker bought, 1 = it sold
    buyer: str
    seller: str
    status: str  # settled | pending

    @property
    def product(self) -> ProductKey:
        return (self.crop_id, self.grade, self.marketing_year)


@dataclass(frozen=True, slots=True)
class Candle:
    day: int  # the period's first sim day
    open: int
    high: int
    low: int
    close: int
    volume: int  # grams
    notional: int  # wei: sum of price * grams
    trades: int
    lots: int  # lots that traded in the period
    pending: int  # trades not settled yet

    @property
    def vwap(self) -> int:
        return self.notional // self.volume


def trade_rows(tape: Tape, years: Mapping[int, int]) -> list[TradeRow]:
    """The tape's trades in engine order, without the busted ones. A fill the operator has not
    pulled yet (no settlement on the tape) is pending."""
    status = {s.fill_id: s.status for s in tape.settlements}
    out: list[TradeRow] = []
    for t in sorted(tape.trades, key=lambda x: (x.seq, x.fill_id)):
        st = status.get(t.fill_id, "matched")
        if st == "busted":
            continue
        buyer, seller = (t.taker, t.maker) if t.taker_side == BUY else (t.maker, t.taker)
        out.append(
            TradeRow(
                t.fill_id,
                t.lot_id,
                t.product[0],
                t.product[1],
                years.get(t.lot_id),
                t.day,
                t.seq,
                t.price,
                t.amount,
                t.taker_side,
                buyer,
                seller,
                SETTLED if st == SETTLED else PENDING,
            )
        )
    return out


def select(
    rows: Iterable[TradeRow],
    *,
    lot: int | None = None,
    crop: int | None = None,
    grade: int | None = None,
    year: int | None = None,
    until_day: int | None = None,
) -> list[TradeRow]:
    """The rows of a lot or a product (any filter left None matches all), up to `until_day`."""
    return [
        r
        for r in rows
        if (lot is None or r.lot_id == lot)
        and (crop is None or r.crop_id == crop)
        and (grade is None or r.grade == grade)
        and (year is None or r.marketing_year == year)
        and (until_day is None or r.day <= until_day)
    ]


def period_start(day: int, interval: str, start: date | None = None) -> int:
    """The first sim day of the period `day` falls in (never before day 0)."""
    if interval == "day":
        return day
    if interval not in INTERVALS:
        raise ValueError(f"interval must be one of {INTERVALS}")
    if start is None:
        size = 7 if interval == "week" else 30
        return day - day % size
    d = start + timedelta(days=day)
    first = d - timedelta(days=d.weekday()) if interval == "week" else d.replace(day=1)
    return max(0, day - (d - first).days)


def candles(rows: Iterable[TradeRow], interval: str, start: date | None = None) -> list[Candle]:
    """OHLCV per period, in time order; only periods with a trade."""
    groups: dict[int, list[TradeRow]] = {}
    for r in sorted(rows, key=lambda x: (x.day, x.seq, x.fill_id)):
        groups.setdefault(period_start(r.day, interval, start), []).append(r)
    out: list[Candle] = []
    for day, group in sorted(groups.items()):
        prices = [r.price for r in group]
        out.append(
            Candle(
                day,
                group[0].price,
                max(prices),
                min(prices),
                group[-1].price,
                sum(r.amount for r in group),
                sum(r.price * r.amount for r in group),
                len(group),
                len({r.lot_id for r in group}),
                sum(1 for r in group if r.status != SETTLED),
            )
        )
    return out


def index(
    rows: Iterable[TradeRow], interval: str, start: date | None = None
) -> dict[ProductKey, list[Candle]]:
    """The product index: each product's candles over all its lots (the value is the VWAP)."""
    by_product: dict[ProductKey, list[TradeRow]] = {}
    for r in rows:
        by_product.setdefault(r.product, []).append(r)
    return {
        p: candles(group, interval, start)
        for p, group in sorted(by_product.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2] or 0))
    }
