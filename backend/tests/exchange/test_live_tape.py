"""The live tape (M7.6.3): the engine's log replayed into books and trades, on hand-made events in
the engine's JSON shape (no engine, no database)."""

from typing import Any

from citrus.exchange.metrics import quality
from citrus.exchange.metrics.live import FillTimes, LogRow, RefPrices, tape_from_log

P = 10**13
KG = 1_000
PROD = (1, 1)
A, B, C, D = (f"0x{c * 40}" for c in "abcd")


def accepted(h: str, seq: int, trader: str, side: int, price: int, amount: int) -> dict[str, Any]:
    order = {
        "trader": trader,
        "side": side,
        "lotId": "1",
        "amount": str(amount),
        "pricePerGram": str(price * P),
    }
    return {"type": "accepted", "seq": seq, "order_hash": h, "order": order}


def filled(
    fill_id: int, maker: str, taker: str, maker_side: int, buyer: str, seller: str, amount: int, price: int
) -> dict[str, Any]:
    return {
        "type": "filled",
        "fill_id": str(fill_id),
        "lot_id": "1",
        "maker_hash": maker,
        "taker_hash": taker,
        "maker_side": maker_side,
        "buyer": buyer,
        "seller": seller,
        "amount": str(amount),
        "price_per_gram": str(price * P),
        "fee_preview": "0",
    }


def rested(h: str, remaining: int) -> dict[str, Any]:
    return {"type": "rested", "order_hash": h, "lot_id": "1", "remaining": str(remaining)}


def rows(timed: bool = True) -> list[LogRow]:
    events = [
        [{"type": "day_advanced", "day": 10}],
        [{"type": "lot_registered", "lot_id": "1", "expiry_day": 30}],
        [accepted("0xa", 0, A, 1, 2510, 5 * KG), rested("0xa", 5 * KG)],  # ask 25.10
        [accepted("0xb", 1, B, 0, 2490, 3 * KG), rested("0xb", 3 * KG)],  # bid 24.90
        # C buys 7 kg up to 25.20: takes A's 5 kg, rests 2 kg as the best bid.
        [
            accepted("0xc", 2, C, 0, 2520, 7 * KG),
            filled(0, "0xa", "0xc", 1, C, A, 5 * KG, 2510),
            rested("0xc", 2 * KG),
        ],
        [
            {
                "type": "cancelled",
                "order_hash": "0xb",
                "lot_id": "1",
                "remaining": str(3 * KG),
                "source": "user",
            }
        ],
        [{"type": "day_advanced", "day": 11}],
        # D sells 2 kg down to 25.00: takes C's resting 2 kg at 25.20.
        [accepted("0xd", 3, D, 1, 2500, 2 * KG), filled(1, "0xc", "0xd", 0, C, D, 2 * KG, 2520)],
        # Fill 1 is busted, D to blame: C comes back.
        [
            {"type": "fill_busted", "fill_id": "1", "culprit": "taker"},
            {"type": "stale", "order_hash": "0xd", "lot_id": "1", "fill_id": "1"},
            {"type": "restored", "order_hash": "0xc", "lot_id": "1", "remaining": str(2 * KG)},
        ],
        [
            {"type": "day_advanced", "day": 12},
            {
                "type": "expired",
                "order_hash": "0xc",
                "lot_id": "1",
                "remaining": str(2 * KG),
                "reason": "valid_until",
            },
        ],
        [{"type": "lot_closed", "lot_id": "1"}],
    ]
    return [LogRow(i + 1, e, float(100 + 10 * i) if timed else None) for i, e in enumerate(events)]


REFS = RefPrices([(PROD, 9, 2500 * P), (PROD, 11, 2600 * P)], {PROD: 2400 * P})
FILLS = [FillTimes(0, "settled", 141.0, 142.0, 146.0), FillTimes(1, "busted", 171.0, 172.0, 180.0)]


def test_books_follow_the_log() -> None:
    tape = tape_from_log(rows(), {1: PROD}, REFS, FILLS, now=300.0)
    assert tape.unit == "second"
    after_c = [b for b in tape.books if b.seq == 5][-1]
    assert [(o.price // P, o.remaining, o.trader) for o in after_c.bids] == [
        (2520, 2 * KG, C),
        (2490, 3 * KG, B),
    ]
    assert after_c.asks == ()
    after_restore = [b for b in tape.books if b.seq == 9][-1]
    assert [(o.price // P, o.remaining) for o in after_restore.bids] == [(2520, 2 * KG)]
    assert [b.open for b in tape.books if b.seq == 11] == [False]
    assert tape.end_t == 300.0


def test_trades_carry_the_arrival_quotes_and_takers_their_fills() -> None:
    tape = tape_from_log(rows(), {1: PROD}, REFS, FILLS)
    first, second = tape.trades
    assert (first.taker_side, first.arrival_bid, first.arrival_ask, first.maker, first.taker) == (
        0,
        2490 * P,
        2510 * P,
        A,
        C,
    )
    assert (second.taker_side, second.arrival_bid, second.arrival_ask, second.maker, second.taker) == (
        1,
        2520 * P,
        None,
        C,
        D,
    )
    assert (first.day, second.day) == (10, 11)
    assert (first.ref, second.ref) == (2500 * P, 2600 * P)  # the feed's report of the day
    taker = tape.takers[0]
    assert (taker.trader, taker.amount, taker.filled, taker.notional) == (
        C,
        7 * KG,
        5 * KG,
        5 * KG * 2510 * P,
    )
    assert (tape.placed, tape.cancelled) == (4, 1)


def test_settlement_latency_from_the_operator_times() -> None:
    tape = tape_from_log(rows(), {1: PROD}, REFS, FILLS)
    q = quality(tape)
    # Fill 0 matched at t=140 (row 5), settled at 146; fill 1 matched at 170, busted at 180.
    assert q.latency["match_to_settled"]["p50"] == 6 and q.latency["match_to_settled"]["max"] == 10
    assert q.busted_share == 0.5


def test_a_window_rebuilds_the_book_before_it() -> None:
    tape = tape_from_log(rows(), {1: PROD}, REFS, FILLS, since_day=11)
    assert tape.start_t == 160.0
    first = tape.books[0]
    assert (first.t, [o.price // P for o in first.bids]) == (160.0, [2520])  # C's 2 kg, from before
    assert [t.fill_id for t in tape.trades] == [1] and tape.placed == 1


def test_without_clock_the_tape_counts_events() -> None:
    tape = tape_from_log(rows(timed=False), {1: PROD}, REFS, FILLS)
    assert tape.unit == "event" and tape.trades[0].t == 5.0
    assert quality(tape).latency["match_to_settled"]["n"] == 0  # no times, no latency


def test_old_rows_without_a_clock_do_not_spoil_a_later_window() -> None:
    mixed = [LogRow(r.seq, r.events, r.logged_at if r.seq >= 7 else None) for r in rows()]  # day 11 on: timed
    assert tape_from_log(mixed, {1: PROD}, REFS, FILLS).unit == "event"
    windowed = tape_from_log(mixed, {1: PROD}, REFS, FILLS, since_day=11)
    assert windowed.unit == "second" and windowed.start_t == 160.0


def test_a_fill_the_operator_has_not_pulled_still_waits() -> None:
    """M7 review: the engine's log is the set of fills. With the operator down, fill 1 has no
    `spot_fills` row yet; it counts as waiting (`unseen`), not as missing from the queue."""
    q = quality(tape_from_log(rows(), {1: PROD}, REFS, FILLS[:1]))
    assert q.trades == 2 and q.unsettled == 1
    tape = tape_from_log(rows(), {1: PROD}, REFS, [])
    assert [(s.fill_id, s.status, s.t_seen) for s in tape.settlements] == [
        (0, "unseen", None),
        (1, "unseen", None),
    ]
    assert quality(tape).unsettled == 2 and quality(tape).latency["match_to_settled"]["n"] == 0
