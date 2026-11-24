"""Positions of an account (M8.5, ADR-0012): what it holds of each lot, what that cost, what its
sales brought. Pure: chain events in, positions out.

Every change of an account's lot balance is an ERC-1155 transfer (`TransferSingle` / `TransferBatch`
of `CitrusHarvestToken`). What it was comes from the other events of the same transaction:

* from 0x0 with a `Claimed` of the lot: a claim (also any other mint);
* with a matching `Settled` (lot, seller, buyer, grams): an exchange trade. The buyer pays
  grams·price plus the fee when it was the taker; the seller gets grams·price less the fee when it was;
* with a matching marketplace `Purchased` (seller, buyer, grams): the buyer pays the total price,
  the seller gets it less the fee;
* to the Hal with a `HalPurchase` (seller, lot, grams): a Hal sale for its total price;
* to 0x0 otherwise: consumed or destroyed (no money); between accounts otherwise: a transfer.

Costs (the user's decision, ADR-0012): a claim, or anything that came in without a price, costs what
the Hal would have paid for it that day; a purchase costs what was paid, fee included. A lot's cost
is averaged: what leaves takes `cost · grams / held` with it (rounded down, the rest stays with the
lot). Selling realizes proceeds − cost; consumption and transfers out take their cost away without
a result. All amounts are integers: grams and SIM-wei.

The Hal value of `grams` at a reference price: the area under the Hal's price curve from an empty
day (`HalBuyer._priceFor`, bought = 0). Grams over the daily limit are valued as further full days at
the same reference. The day's earlier purchases and the Hal's budget are not counted: this is a cost
basis, not a quote.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from citrus.simulation.model import hal_quote

ZERO = "0x0000000000000000000000000000000000000000"
BUY, SELL = 0, 1

ACQUIRE = ("claim", "spot_buy", "market_buy", "transfer_in")
SALES = ("spot_sell", "market_sell", "hal_sale")


@dataclass(frozen=True, slots=True)
class Event:
    """A chain event as stored (`chain_events`), with its sim day."""

    block: int
    log_index: int
    tx_hash: str
    name: str
    args: Mapping[str, Any]
    day: int

    @property
    def seq(self) -> tuple[int, int]:
        return (self.block, self.log_index)


@dataclass(frozen=True, slots=True)
class Move:
    """One change of the account's balance of a lot."""

    seq: tuple[int, int]
    day: int
    lot_id: int
    grams: int  # > 0
    # claim | spot_buy | market_buy | transfer_in | spot_sell | market_sell | hal_sale | consumed |
    # transfer_out
    kind: str
    cash: int | None  # wei paid (acquisitions) or received (sales); None where no money moved


@dataclass(slots=True)
class Position:
    lot_id: int
    held: int = 0  # grams
    cost: int = 0  # wei: the cost of what is held
    cost_known: bool = True  # False once something came in without a Hal price to value it
    realized: int = 0  # wei: sales' proceeds − their cost
    proceeds: int = 0
    acquired: dict[str, int] = field(default_factory=dict)  # kind -> grams
    disposed: dict[str, int] = field(default_factory=dict)  # kind -> grams
    disposed_cost: int = 0  # wei: cost taken away by consumption and transfers out


# ---------------------------------------------------------------------------- the Hal's value


def hal_value(ref_price_per_gram: int, limit: int, slope_bps: int, grams: int) -> int:
    """What the Hal pays for `grams` from an empty day at this reference; over the daily limit, the
    rest as further full days (see the module's docstring)."""
    if grams <= 0 or ref_price_per_gram <= 0 or limit <= 0:
        return 0
    full, rest = divmod(grams, limit)
    total = full * hal_quote(ref_price_per_gram, 0, limit, limit, slope_bps) if full else 0
    if rest:
        total += hal_quote(ref_price_per_gram, 0, rest, limit, slope_bps)
    return total


@dataclass(frozen=True, slots=True)
class HalConfig:
    seq: tuple[int, int]
    crop_id: int
    grade: int
    ref_price_per_gram: int | None  # None: the limit and slope only (a ReferenceSynced keeps them)
    limit: int | None
    slope_bps: int | None


class HalHistory:
    """The Hal's product settings over time (`ProductConfigured`, `ReferenceSynced`): its state at
    any point of the chain."""

    def __init__(self, events: Iterable[Event]) -> None:
        self.steps: dict[tuple[int, int], list[HalConfig]] = {}
        for e in sorted(events, key=lambda x: x.seq):
            a = e.args
            key = (int(a["cropId"]), int(a["grade"]))
            if e.name == "ProductConfigured":
                step = HalConfig(
                    e.seq, *key, int(a["refPricePerGram"]), int(a["dailyLimitGrams"]), int(a["slopeBps"])
                )
            elif e.name == "ReferenceSynced":
                step = HalConfig(e.seq, *key, int(a["refPricePerGram"]), None, None)
            else:
                continue
            self.steps.setdefault(key, []).append(step)

    def at(self, crop_id: int, grade: int, seq: tuple[int, int]) -> tuple[int, int, int] | None:
        """(reference, daily limit, slope) in effect just before `seq`, or None if unconfigured."""
        ref = limit = slope = None
        for step in self.steps.get((crop_id, grade), []):
            if step.seq >= seq:
                break
            if step.limit is not None:
                limit, slope = step.limit, step.slope_bps
            if step.ref_price_per_gram is not None:
                ref = step.ref_price_per_gram
        if ref is None or limit is None or slope is None:
            return None
        return ref, limit, slope

    def value(self, crop_id: int, grade: int, grams: int, seq: tuple[int, int]) -> int | None:
        state = self.at(crop_id, grade, seq)
        return None if state is None else hal_value(state[0], state[1], state[2], grams)


# ---------------------------------------------------------------------------- moves


def _transfers(e: Event) -> list[tuple[int, str, str, int]]:
    """(lot, from, to, grams) of an ERC-1155 transfer event."""
    a = e.args
    frm, to = str(a["from"]).lower(), str(a["to"]).lower()
    if e.name == "TransferSingle":
        return [(int(a["id"]), frm, to, int(a["value"]))]
    return [(int(i), frm, to, int(v)) for i, v in zip(a["ids"], a["values"], strict=True)]


def moves(account: str, events: Iterable[Event]) -> list[Move]:
    """The account's balance changes, in chain order, from the events of the transactions that
    moved its lots (transfers and the market events beside them)."""
    me = account.lower()
    by_tx: dict[str, list[Event]] = {}
    for e in sorted(events, key=lambda x: x.seq):
        by_tx.setdefault(e.tx_hash, []).append(e)
    out: list[Move] = []
    for events_of_tx in sorted(by_tx.values(), key=lambda evs: evs[0].seq):
        tx = _Tx(events_of_tx)
        for e in events_of_tx:
            if e.name not in ("TransferSingle", "TransferBatch"):
                continue
            for lot, frm, to, grams in _transfers(e):
                if grams <= 0 or me not in (frm, to) or frm == to:
                    continue
                out.append(_classify(me, e, lot, frm, to, grams, tx.find))
    return out


class _Tx:
    """The events of one transaction; each market event explains one transfer only."""

    def __init__(self, events: list[Event]) -> None:
        self.events = events
        self.used: set[tuple[int, int]] = set()

    def find(self, name: str, test: Callable[[Mapping[str, Any]], bool]) -> Event | None:
        for e in self.events:
            if e.name == name and e.seq not in self.used and test(e.args):
                self.used.add(e.seq)
                return e
        return None


def _classify(
    me: str,
    e: Event,
    lot: int,
    frm: str,
    to: str,
    grams: int,
    find: Callable[[str, Callable[[Mapping[str, Any]], bool]], Event | None],
) -> Move:
    def low(x: Any) -> str:
        return str(x).lower()

    def move(kind: str, cash: int | None) -> Move:
        return Move(e.seq, e.day, lot, grams, kind, cash)

    if to == me:
        if frm == ZERO:
            find("Claimed", lambda a: int(a["lotId"]) == lot)
            return move("claim", None)
        settled = find(
            "Settled",
            lambda a: (
                int(a["lotId"]) == lot
                and low(a["seller"]) == frm
                and low(a["buyer"]) == me
                and int(a["amount"]) == grams
            ),
        )
        if settled is not None:
            a = settled.args
            fee = int(a["fee"]) if int(a["makerSide"]) == SELL else 0  # the buyer took
            return move("spot_buy", int(a["pricePerGram"]) * grams + fee)
        bought = find(
            "Purchased",
            lambda a: low(a["seller"]) == frm and low(a["buyer"]) == me and int(a["amount"]) == grams,
        )
        if bought is not None:
            return move("market_buy", int(bought.args["totalPrice"]))
        return move("transfer_in", None)

    # From the account.
    hal = find(
        "HalPurchase",
        lambda a: low(a["seller"]) == me and int(a["lotId"]) == lot and int(a["grams"]) == grams,
    )
    if hal is not None:
        return move("hal_sale", int(hal.args["totalPrice"]))
    if to == ZERO:
        return move("consumed", None)
    settled = find(
        "Settled",
        lambda a: (
            int(a["lotId"]) == lot
            and low(a["seller"]) == me
            and low(a["buyer"]) == to
            and int(a["amount"]) == grams
        ),
    )
    if settled is not None:
        a = settled.args
        fee = int(a["fee"]) if int(a["makerSide"]) == BUY else 0  # the seller took
        return move("spot_sell", int(a["pricePerGram"]) * grams - fee)
    sold = find(
        "Purchased",
        lambda a: low(a["seller"]) == me and low(a["buyer"]) == to and int(a["amount"]) == grams,
    )
    if sold is not None:
        a = sold.args
        return move("market_sell", int(a["totalPrice"]) - int(a["fee"]))
    return move("transfer_out", None)


# ---------------------------------------------------------------------------- positions


def positions(
    moves: Iterable[Move],
    products: Mapping[int, tuple[int, int]],  # lot -> (crop, grade)
    hal: HalHistory,
) -> dict[int, Position]:
    """Average-cost positions per lot from the moves, in chain order."""
    out: dict[int, Position] = {}
    for m in sorted(moves, key=lambda x: x.seq):
        p = out.setdefault(m.lot_id, Position(m.lot_id))
        if m.kind in ACQUIRE:
            if m.cash is not None:
                cost = m.cash
            else:
                crop, grade = products.get(m.lot_id, (0, 0))
                value = hal.value(crop, grade, m.grams, m.seq)
                if value is None:
                    p.cost_known = False
                cost = value or 0
            p.held += m.grams
            p.cost += cost
            p.acquired[m.kind] = p.acquired.get(m.kind, 0) + m.grams
            continue
        # A disposal: its share of the cost leaves with it.
        taken = p.cost * m.grams // p.held if p.held > 0 else 0
        p.held -= m.grams
        p.cost -= taken
        p.disposed[m.kind] = p.disposed.get(m.kind, 0) + m.grams
        if m.kind in SALES and m.cash is not None:
            p.proceeds += m.cash
            p.realized += m.cash - taken
        else:
            p.disposed_cost += taken
    return out


# ---------------------------------------------------------------------------- valuation


def bid_value(bids: Iterable[tuple[int, int]], grams: int) -> tuple[int, int]:
    """(value, grams) of selling up to `grams` into the bids (price, grams), best first: what the
    book would pay now. Fewer grams than asked when the book is thin."""
    value = filled = 0
    for price, size in bids:
        if filled >= grams:
            break
        take = min(size, grams - filled)
        value += price * take
        filled += take
    return value, filled
