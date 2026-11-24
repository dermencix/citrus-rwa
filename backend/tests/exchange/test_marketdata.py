"""Market data of the trading terminal (M8.1, ADR-0012): trade rows, candles and the product index,
computed by hand."""

from datetime import date

import pytest

from citrus.exchange import marketdata
from citrus.exchange.marketdata import PENDING, SETTLED, Candle, candles, index, period_start, trade_rows
from citrus.exchange.metrics.tape import Settlement, Tape, Trade

KG = 1_000
START = date(2026, 9, 2)  # a Wednesday: day 5 is a Monday, day 29 is 1 October


def trade(fill: int, lot: int, day: int, seq: int, price: int, kg: int, taker_side: int = 0) -> Trade:
    product = (2, 1) if lot == 3 else (1, 1)
    return Trade(
        float(seq), seq, fill, lot, product, day, taker_side, price, kg * KG, "maker", "taker", None, None
    )


def settled(fill: int, status: str = "settled") -> Settlement:
    return Settlement(fill, 0, (0, 0), 0.0, None, None, None, status)


@pytest.fixture
def tape() -> Tape:
    """Product (1, 1) in 2026: lots 1 and 2; product (2, 1): lot 3, year unknown. Fill 1 is being
    sent, 4 was busted on chain, 5 is not pulled by the operator yet."""
    return Tape(
        "second",
        0,
        100,
        trades=[
            trade(0, 1, 3, 10, 2500, 2),
            trade(1, 1, 3, 11, 2600, 1, taker_side=1),
            trade(2, 2, 3, 12, 2400, 3),
            trade(6, 3, 4, 15, 1000, 1),
            trade(3, 1, 5, 20, 2550, 2),
            trade(4, 1, 6, 30, 9999, 5),
            trade(7, 2, 8, 35, 2500, 1),
            trade(5, 1, 12, 40, 2700, 1),
        ],
        settlements=[
            settled(0),
            settled(1, "sending"),
            settled(2),
            settled(3),
            settled(4, "busted"),
            settled(6),
            settled(7),
        ],
    )


def rows_of(tape: Tape) -> list[marketdata.TradeRow]:
    return trade_rows(tape, {1: 2026, 2: 2026})


def test_trade_rows_leave_out_busted_fills_and_mark_pending_ones(tape: Tape) -> None:
    rows = rows_of(tape)
    assert [r.fill_id for r in rows] == [0, 1, 2, 6, 3, 7, 5]  # engine order, no fill 4
    status = {r.fill_id: r.status for r in rows}
    assert status[1] == status[5] == PENDING and status[0] == SETTLED
    first, second = rows[0], rows[1]
    assert (first.buyer, first.seller) == ("taker", "maker")  # the taker bought
    assert (second.buyer, second.seller) == ("maker", "taker")  # the taker sold
    assert rows[3].product == (2, 1, None) and first.product == (1, 1, 2026)


def test_day_candles_by_hand(tape: Tape) -> None:
    rows = marketdata.select(rows_of(tape), crop=1, grade=1, year=2026)
    day = candles(rows, "day")
    assert [c.day for c in day] == [3, 5, 8, 12]  # days 4, 6 (busted) and the rest: no candle
    three = day[0]
    notional = 2500 * 2 * KG + 2600 * 1 * KG + 2400 * 3 * KG
    assert three == Candle(3, 2500, 2600, 2400, 2400, 6 * KG, notional, 3, 2, 1)
    assert three.vwap == notional // (6 * KG) == 2466  # 2466.67, rounded down
    assert day[-1].pending == 1  # fill 5, not pulled yet


def test_weeks_and_months_follow_the_calendar(tape: Tape) -> None:
    rows = marketdata.select(rows_of(tape), crop=1, grade=1)
    weeks = candles(rows, "week", START)
    assert [c.day for c in weeks] == [0, 5, 12]  # the first week starts on day 0, not Monday (-2)
    w5 = weeks[1]  # days 5 and 8
    assert (w5.open, w5.high, w5.low, w5.close, w5.volume, w5.trades, w5.lots) == (
        2550,
        2550,
        2500,
        2500,
        3 * KG,
        2,
        2,
    )
    assert w5.vwap == (2550 * 2 + 2500) * KG // (3 * KG) == 2533
    (month,) = candles(rows, "month", START)  # all in September
    assert (month.day, month.open, month.close, month.high, month.low) == (0, 2500, 2700, 2700, 2400)
    assert (month.volume, month.trades, month.pending) == (10 * KG, 6, 2)
    # Without a start date: blocks of 7 and 30 sim days.
    assert [c.day for c in candles(rows, "week")] == [0, 7]


def test_period_start() -> None:
    assert period_start(29, "month", START) == 29  # 1 October
    assert period_start(28, "month", START) == 0  # 30 September: the month began before day 0
    assert period_start(13, "week", START) == 12  # a Tuesday
    assert period_start(13, "day", START) == 13
    assert period_start(61, "month") == 60
    with pytest.raises(ValueError, match="interval"):
        period_start(1, "hour")


def test_index_per_product_and_year(tape: Tape) -> None:
    idx = index(rows_of(tape), "day")
    assert list(idx) == [(1, 1, 2026), (2, 1, None)]
    assert [(c.day, c.vwap) for c in idx[(2, 1, None)]] == [(4, 1000)]
    assert idx[(1, 1, 2026)] == candles(marketdata.select(rows_of(tape), crop=1, grade=1), "day")


def test_select_up_to_a_day_and_by_lot(tape: Tape) -> None:
    rows = rows_of(tape)
    assert [r.fill_id for r in marketdata.select(rows, until_day=5)] == [0, 1, 2, 6, 3]
    assert {r.lot_id for r in marketdata.select(rows, lot=2)} == {2}
    assert candles([], "day") == []


def test_a_sandbox_run_gives_the_same_trades() -> None:
    """The sandbox's tape goes through the same functions as the live log: every fill that was not
    busted is a trade row, on its day, and the day candles add up to them."""
    import yaml

    from citrus.bots.sandbox import parse_sandbox
    from citrus.config import BACKEND_ROOT

    raw = yaml.safe_load(
        (BACKEND_ROOT.parent / "scenarios" / "bots" / "sandbox.yaml").read_text(encoding="utf-8")
    )
    sb = parse_sandbox(raw, seed=3, days=12)
    sb.run()
    rows = trade_rows(sb.tape_now(), {})
    fills = [f for f in sb.fills if f.status != "busted"]
    assert fills, "the run traded"
    assert [(r.fill_id, r.day, r.buyer, r.seller, r.amount) for r in rows] == [
        (f.fill_id, f.day, f.buyer, f.seller, f.amount) for f in fills
    ]
    day = candles(rows, "day")
    assert sum(c.volume for c in day) == sum(f.amount for f in fills)
    assert sum(c.trades for c in day) == len(fills)
