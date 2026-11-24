"""Positions (M8.5, ADR-0012): moves from chain events and average-cost positions, by hand."""

from typing import Any

from citrus.exchange.positions import ZERO, Event, HalHistory, hal_value, moves, positions

ME = "0x" + "aa" * 20
B = "0x" + "bb" * 20
C = "0x" + "cc" * 20
D = "0x" + "dd" * 20
E = "0x" + "ee" * 20
HAL = "0x" + "a1" * 20

_log = 0


def ev(block: int, name: str, tx: str, on_day: int, /, **args: Any) -> Event:
    global _log
    _log += 1
    return Event(
        block, _log, tx, name, {k: str(v) if isinstance(v, int) else v for k, v in args.items()}, on_day
    )


def transfer(block: int, tx: str, day: int, lot: int, frm: str, to: str, grams: int) -> Event:
    return ev(block, "TransferSingle", tx, day, id=lot, value=grams, operator=B, **{"from": frm, "to": to})


# The Hal: crop 1 grade 1 at 1000 wei/g, 100 g a day, slope 40%; crop 2 is not configured.
CONFIG = ev(
    1,
    "ProductConfigured",
    "0xc",
    0,
    cropId=1,
    grade=1,
    refPricePerGram=1000,
    dailyLimitGrams=100,
    slopeBps=4000,
)
PRODUCTS = {1: (1, 1), 2: (2, 1)}


def test_hal_value_by_hand() -> None:
    # 50 g: 50 000 gross − ceil(1000·4000·50·50 / (2·100·10 000)) = 50 000 − 5 000.
    assert hal_value(1000, 100, 4000, 50) == 45_000
    # 150 g: a full day (100 000 − 20 000) and 50 g of the next.
    assert hal_value(1000, 100, 4000, 150) == 80_000 + 45_000
    assert hal_value(0, 100, 4000, 50) == 0


def test_hal_history_follows_the_chain() -> None:
    synced = ev(
        5, "ReferenceSynced", "0xs", 4, cropId=1, grade=1, day=4, refPricePerGram=2000, sourceHash="0x"
    )
    hal = HalHistory([CONFIG, synced])
    assert hal.at(1, 1, (3, 0)) == (1000, 100, 4000)
    assert hal.at(1, 1, (6, 0)) == (2000, 100, 4000)  # the reference synced, the curve kept
    assert hal.at(1, 1, (0, 0)) is None  # before any configuration
    assert hal.at(2, 1, (9, 0)) is None


def chain() -> list[Event]:
    return [
        CONFIG,
        # Day 3: the account claims 150 g of lot 1.
        ev(10, "Claimed", "0x1", 3, lotId=1, grams=150, account=ME, recipient=ME),
        transfer(10, "0x1", 3, 1, ZERO, ME, 150),
        # Day 5: sells 50 g on the exchange at 1200, as the taker (it pays the 600 fee).
        transfer(11, "0x2", 5, 1, ME, B, 50),
        ev(
            11,
            "Settled",
            "0x2",
            5,
            lotId=1,
            seller=ME,
            buyer=B,
            amount=50,
            pricePerGram=1200,
            fee=600,
            makerSide=0,
        ),
        # Day 6: sells 30 g to the Hal for 27 000.
        ev(
            12,
            "HalPurchase",
            "0x3",
            6,
            lotId=1,
            seller=ME,
            grams=30,
            totalPrice=27_000,
            cropId=1,
            grade=1,
            day=6,
        ),
        transfer(12, "0x3", 6, 1, ME, HAL, 30),
        # Day 7: buys 20 g at 1100 as the taker (+220 fee).
        transfer(13, "0x4", 7, 1, C, ME, 20),
        ev(
            13,
            "Settled",
            "0x4",
            7,
            lotId=1,
            seller=C,
            buyer=ME,
            amount=20,
            pricePerGram=1100,
            fee=220,
            makerSide=1,
        ),
        # Day 8: sells 10 g on the marketplace for 15 000 (150 fee).
        ev(14, "Purchased", "0x5", 8, listingId=7, seller=ME, buyer=D, amount=10, totalPrice=15_000, fee=150),
        transfer(14, "0x5", 8, 1, ME, D, 10),
        # Day 9: 5 g consumed (burned), 5 g given away.
        transfer(15, "0x6", 9, 1, ME, ZERO, 5),
        transfer(16, "0x7", 9, 1, ME, E, 5),
        # Day 9: claims 40 g of lot 2, whose crop the Hal does not buy.
        ev(17, "Claimed", "0x8", 9, lotId=2, grams=40, account=ME, recipient=ME),
        transfer(17, "0x8", 9, 2, ZERO, ME, 40),
        # Someone else's trade in the same block range: not ours.
        transfer(18, "0x9", 9, 1, B, C, 7),
    ]


def test_moves_are_classified_by_the_events_beside_them() -> None:
    got = [(m.kind, m.lot_id, m.grams, m.cash, m.day) for m in moves(ME, chain())]
    assert got == [
        ("claim", 1, 150, None, 3),
        ("spot_sell", 1, 50, 60_000 - 600, 5),
        ("hal_sale", 1, 30, 27_000, 6),
        ("spot_buy", 1, 20, 22_000 + 220, 7),
        ("market_sell", 1, 10, 15_000 - 150, 8),
        ("consumed", 1, 5, None, 9),
        ("transfer_out", 1, 5, None, 9),
        ("claim", 2, 40, None, 9),
    ]


def test_average_cost_positions_by_hand() -> None:
    hal = HalHistory([CONFIG])
    p = positions(moves(ME, chain()), PRODUCTS, hal)[1]
    # Claim: 150 g at the Hal's value that day, 125 000.
    # Exchange sale: 50/150 of 125 000 = 41 666 leaves; 59 400 − 41 666 = 17 734.
    # Hal sale: 30/100 of 83 334 = 25 000; 27 000 − 25 000 = 2 000.
    # Exchange buy: +20 g at 22 220 -> 90 g, 80 554.
    # Marketplace sale: 10/90 of 80 554 = 8 950; 14 850 − 8 950 = 5 900.
    # Consumed: 5/80 of 71 604 = 4 475 (no result). Given away: 5/75 of 67 129 = 4 475.
    assert p.held == 70
    assert p.realized == 17_734 + 2_000 + 5_900
    assert p.proceeds == 59_400 + 27_000 + 14_850
    assert p.disposed_cost == 4_475 + 4_475
    assert p.cost == 67_129 - 4_475
    assert p.acquired == {"claim": 150, "spot_buy": 20}
    assert p.disposed == {
        "spot_sell": 50,
        "hal_sale": 30,
        "market_sell": 10,
        "consumed": 5,
        "transfer_out": 5,
    }
    assert p.cost_known
    # Conservation: what came in = what is held + what left (cost and grams).
    assert p.cost + (p.proceeds - p.realized) + p.disposed_cost == 125_000 + 22_220


def test_without_a_hal_price_the_cost_is_unknown() -> None:
    p = positions(moves(ME, chain()), PRODUCTS, HalHistory([CONFIG]))[2]
    assert (p.held, p.cost, p.cost_known) == (40, 0, False)


def test_a_batch_with_two_equal_fills_matches_each_once() -> None:
    events = [
        transfer(20, "0xb", 4, 1, ME, B, 10),
        transfer(20, "0xb", 4, 1, ME, B, 10),
        ev(
            20,
            "Settled",
            "0xb",
            4,
            lotId=1,
            seller=ME,
            buyer=B,
            amount=10,
            pricePerGram=1000,
            fee=0,
            makerSide=1,
        ),
        ev(
            20,
            "Settled",
            "0xb",
            4,
            lotId=1,
            seller=ME,
            buyer=B,
            amount=10,
            pricePerGram=1100,
            fee=110,
            makerSide=0,
        ),
    ]
    got = [(m.kind, m.cash) for m in moves(ME, events)]
    assert got == [("spot_sell", 10_000), ("spot_sell", 11_000 - 110)]


def test_transfer_batch_and_incoming_gift() -> None:
    batch = ev(
        30, "TransferBatch", "0xg", 4, ids=["1", "2"], values=["3", "4"], operator=B, **{"from": B, "to": ME}
    )
    got = [(m.kind, m.lot_id, m.grams) for m in moves(ME, [batch])]
    assert got == [("transfer_in", 1, 3), ("transfer_in", 2, 4)]
    # A gift costs the Hal's value that day, like a claim.
    p = positions(moves(ME, [CONFIG, batch]), PRODUCTS, HalHistory([CONFIG]))[1]
    assert p.cost == hal_value(1000, 100, 4000, 3)


def test_bid_value_walks_the_book() -> None:
    from citrus.exchange.positions import bid_value

    bids = [(1200, 5), (1100, 10)]
    assert bid_value(bids, 8) == (1200 * 5 + 1100 * 3, 8)
    assert bid_value(bids, 40) == (1200 * 5 + 1100 * 10, 15)  # a thin book takes only 15 g
    assert bid_value([], 5) == (0, 0)
