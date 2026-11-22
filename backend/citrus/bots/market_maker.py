"""Market maker strategy (M7.6.1, ADR-0009): a pure function from what the bot sees to what it
does. No I/O, no clock, no randomness: the same snapshot always gives the same plan, so the strategy
can run unchanged inside `citrus simulate` later (M7.6.4).

Model, in short (docs/research/m7-6-piyasa-yapici.md):

* **Anchor.** The mid price is the Hal's reference price for the lot's crop and grade (the price
  the feed syncs into `HalBuyer`). The Hal is every holder's outside option, so it is the natural
  fair value of a lot. Where the Hal has no product, the feed's fresh price (the same signed
  source) is the anchor; without either the lot gets no quotes.
* **Inventory skew.** The bot is long only (it never sells what it does not hold). Its position in
  a lot, as a share of the lot cap, moves both sides down linearly, up to `skew_max_bps`: holding
  more, it bids less and sells sooner. A linear form of the Avellaneda–Stoikov reservation price.
* **Ladder.** `levels` quotes per side, `level_step_bps` apart, bids rounded down and asks rounded
  up to the exchange tick. Every quote is post-only: the bot never takes and never pays the fee.
* **Against the Hal.** A seller does not sell below what the Hal pays for the same grams, so a bid
  under the Hal's average price is lifted one tick above it, but never past `min_half_spread_bps`
  under the mid: the bot competes when the Hal's daily quota has pushed its price down. An ask is
  never under the Hal's price either (the bot would rather sell to the Hal).
* **Limits.** Open bids plus unsettled buys stay within the capital (the API's `buy_cost` rule,
  fee included, so the API accepts every order the bot makes); position plus open bids stay within
  the lot and total caps; asks never exceed the free inventory.
* **Expiry.** Bids stop `stop_buy_days` before the lot's last day, asks come down from `exit_days`,
  and from `hal_exit_days` the bot cancels and sells what is left to the Hal, as far as the Hal's
  daily quota and budget allow.
* **Requoting.** An open order up to `requote_bps` less aggressive than its target (a bid below
  it, an ask above it) and holding between half and all of the target size stays; everything else
  is cancelled and replaced. So a move against the bot is followed at once, a move in its favour
  only past the threshold, and a kept order never crosses the bot's other quotes. Orders live
  `order_life_days`, so quotes disappear on their own if the bot stops.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from citrus.bots.params import MarketMakerParams
from citrus.exchange.checks import buy_cost
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, PRICE_TICK, SELL
from citrus.simulation.model import hal_quote

BPS = 10_000


# ---------------------------------------------------------------------------- inputs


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
class LotView:
    lot_id: int
    crop_id: int
    grade: int
    expiry_day: int
    book_open: bool  # the engine has the lot's book and it is open
    bids: tuple[Level, ...]  # the whole book, best first, the bot's own orders included
    asks: tuple[Level, ...]
    inventory_g: int  # lot tokens the bot holds (indexed)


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
class Snapshot:
    day: int
    fee_bps: int
    sim_balance: int
    sim_allowance: int
    hal_budget: int  # SIM the Hal holds to pay with
    hal: Mapping[tuple[int, int], HalProduct]  # (crop, grade) -> product
    lots: tuple[LotView, ...]
    orders: tuple[OwnOrder, ...]
    pending: tuple[PendingFill, ...]
    # (crop, grade) -> the feed's latest price, only when fresh: the anchor where the Hal has no
    # product (a chain set up without `citrus simulate`, e.g. kumluca-2026).
    feed: Mapping[tuple[int, int], int] = field(default_factory=dict)


# ---------------------------------------------------------------------------- outputs


@dataclass(frozen=True, slots=True)
class Quote:
    lot_id: int
    side: int
    level: int
    price_per_gram: int
    amount: int
    valid_until_day: int


@dataclass(frozen=True, slots=True)
class HalSale:
    lot_id: int
    grams: int
    min_price_per_gram: int
    expected_total: int


@dataclass(frozen=True, slots=True)
class Plan:
    cancel: tuple[str, ...]  # order hashes, cancelled before anything is placed
    place: tuple[Quote, ...]
    keep: tuple[str, ...]
    hal_sales: tuple[HalSale, ...]
    notes: tuple[str, ...]
    budget: int  # SIM the bids may tie up: min(capital cap, balance, allowance)
    buy_commitment: int  # what the final bids and unsettled buys need (the API's rule)
    position_g: int  # grams held plus bought minus sold, unsettled fills included

    def is_empty(self) -> bool:
        return not (self.cancel or self.place or self.hal_sales)


# ---------------------------------------------------------------------------- arithmetic


def floor_tick(price: int) -> int:
    return price - price % PRICE_TICK


def ceil_tick(price: int) -> int:
    return -(-price // PRICE_TICK) * PRICE_TICK


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def level_sizes(p: MarketMakerParams) -> list[int]:
    sizes = [p.size_g]
    for _ in range(1, p.levels):
        sizes.append(sizes[-1] * p.size_growth_bps // BPS)
    return sizes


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


def max_buy_grams(price: int, notional: int, pending_cost: int, budget: int, fee_bps: int) -> int:
    """The most grams at `price` that keep buy_cost(notional + price*g) + pending within budget."""
    room = budget - pending_cost
    if room <= 0 or buy_cost(notional, fee_bps) > room:
        return 0
    grams = max(0, (room * BPS // (BPS + fee_bps) - notional) // price)
    while grams > 0 and buy_cost(notional + price * grams, fee_bps) > room:
        grams -= 1
    return grams


# ---------------------------------------------------------------------------- the strategy


@dataclass(slots=True)
class _Candidate:
    """A quote of the final state: kept (has a hash) or new."""

    lot_id: int
    side: int
    level: int
    price_per_gram: int
    amount: int
    valid_until_day: int
    order_hash: str | None = None


@dataclass(slots=True)
class _LotState:
    lot: LotView
    product: HalProduct | None
    mid: int  # the anchor: the Hal's reference, else the fresh feed price, else 0 (no quotes)
    days_left: int
    position: int  # held + unsettled buys - unsettled sells
    sellable: int  # held - unsettled sells
    pending_any: bool
    own: list[OwnOrder] = field(default_factory=list)


def _anchor(product: HalProduct | None, feed_price: int) -> int:
    if product is not None and product.ref_price_per_gram > 0:
        return product.ref_price_per_gram
    return feed_price


def _others(levels: Iterable[Level], own: Iterable[OwnOrder], side: int) -> list[Level]:
    """The book side without the bot's own open orders."""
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


def _bid_targets(st: _LotState, p: MarketMakerParams, snap: Snapshot, skew: int, valid: int) -> list[Quote]:
    mid = st.mid
    others_asks = _others(st.lot.asks, st.own, SELL)
    best_ask = min((lv.price_per_gram for lv in others_asks), default=None)
    cap = floor_tick(mid * (BPS - p.min_half_spread_bps - skew) // BPS)
    out: list[Quote] = []
    prev: int | None = None
    for i, size in enumerate(level_sizes(p)):
        price = floor_tick(mid * (BPS - p.half_spread_bps - skew - i * p.level_step_bps) // BPS)
        hal = hal_total(st.product, size, snap.hal_budget)
        if hal is not None and price * size <= hal:
            price = floor_tick(hal // size) + PRICE_TICK  # one tick better than the Hal
        if price > cap:
            continue
        if best_ask is not None and price >= best_ask:
            price = best_ask - PRICE_TICK  # post-only: stay behind the other side
        if prev is not None and price >= prev:
            price = prev - PRICE_TICK
        if price <= 0 or (hal is not None and price * size <= hal):
            continue
        out.append(Quote(st.lot.lot_id, BUY, i, price, size, valid))
        prev = price
    return out


def _ask_targets(
    st: _LotState, p: MarketMakerParams, snap: Snapshot, skew: int, valid: int, best_own_bid: int | None
) -> list[Quote]:
    mid = st.mid
    others_bids = _others(st.lot.bids, st.own, BUY)
    best_bid = max((lv.price_per_gram for lv in others_bids), default=None)
    floor_price = max(best_bid or 0, best_own_bid or 0)
    discount = p.exit_discount_bps if st.days_left <= p.exit_days else 0
    left = st.sellable
    out: list[Quote] = []
    prev: int | None = None
    for i, size in enumerate(level_sizes(p)):
        amount = min(size, left)
        if amount < MIN_ORDER_GRAMS:
            break
        price = ceil_tick(
            _ceil_div(mid * (BPS + p.half_spread_bps - skew - discount + i * p.level_step_bps), BPS)
        )
        hal = hal_total(st.product, amount, snap.hal_budget)
        if hal is not None:
            price = max(price, ceil_tick(_ceil_div(hal, amount)))  # never under the Hal
        if floor_price and price <= floor_price:
            price = floor_price + PRICE_TICK  # post-only, and above the bot's own bids
        if prev is not None and price <= prev:
            price = prev + PRICE_TICK
        out.append(Quote(st.lot.lot_id, SELL, i, price, amount, valid))
        prev = price
        left -= amount
    return out


def _keep(o: OwnOrder, t: _Candidate, p: MarketMakerParams, day: int) -> bool:
    return (
        o.side == t.side
        and o.valid_until_day > day  # still alive tomorrow; otherwise renewed today
        # Never more aggressive than the target (a bid not above it, an ask not below it): a kept
        # quote then never crosses the bot's other quotes nor ties up more capital than its target.
        and (t.price_per_gram - o.price_per_gram) * (1 if t.side == BUY else -1) >= 0
        and abs(o.price_per_gram - t.price_per_gram) * BPS <= p.requote_bps * t.price_per_gram
        and t.amount // 2 <= o.remaining <= t.amount
    )


class _Limits:
    """Capital, inventory and free-inventory limits over a set of quotes, in priority order: bids
    by lot rank then level, asks by lot then level. A new quote may shrink (down to 1 kg); a kept
    order may not (it is dropped, i.e. cancelled)."""

    def __init__(
        self,
        states: Mapping[int, _LotState],
        rank: Mapping[int, int],
        budget: int,
        pending_cost: int,
        fee_bps: int,
        p: MarketMakerParams,
    ) -> None:
        self.states = states
        self.rank = rank
        self.budget = budget
        self.pending_cost = pending_cost
        self.fee_bps = fee_bps
        self.p = p

    def apply(self, cands: Iterable[_Candidate]) -> tuple[list[_Candidate], list[tuple[_Candidate, str]]]:
        p = self.p
        accepted: list[_Candidate] = []
        dropped: list[tuple[_Candidate, str]] = []
        notional = 0
        lot_room = {i: p.inv_cap_lot_g - max(0, st.position) for i, st in self.states.items()}
        total_room = p.inv_cap_total_g - sum(max(0, st.position) for st in self.states.values())
        sell_room = {i: st.sellable for i, st in self.states.items()}
        max_bid: dict[int, int] = {}
        cands = list(cands)

        def take(c: _Candidate, grams: int, why: str) -> bool:
            if grams < c.amount and (c.order_hash is not None or grams < MIN_ORDER_GRAMS):
                dropped.append((c, f"lot {c.lot_id} {_side_name(c.side)} L{c.level}: {why}"))
                return False
            accepted.append(c if grams == c.amount else replace(c, amount=grams))
            return True

        bids = sorted(
            (c for c in cands if c.side == BUY),
            key=lambda c: (self.rank.get(c.lot_id, len(self.rank)), c.lot_id, c.level),
        )
        for c in bids:
            grams = min(c.amount, lot_room.get(c.lot_id, 0), total_room)
            grams = min(
                grams, max_buy_grams(c.price_per_gram, notional, self.pending_cost, self.budget, self.fee_bps)
            )
            if take(c, grams, "over the capital or inventory limit"):
                grams = accepted[-1].amount
                notional += c.price_per_gram * grams
                lot_room[c.lot_id] -= grams
                total_room -= grams
                max_bid[c.lot_id] = max(max_bid.get(c.lot_id, 0), c.price_per_gram)

        for c in sorted((c for c in cands if c.side == SELL), key=lambda c: (c.lot_id, c.level)):
            if c.price_per_gram <= max_bid.get(c.lot_id, 0):
                take(c, 0, "would cross the bot's own bid")
                continue
            grams = min(c.amount, sell_room.get(c.lot_id, 0))
            if take(c, grams, "over the free inventory"):
                sell_room[c.lot_id] -= accepted[-1].amount
        return accepted, dropped


def _side_name(side: int) -> str:
    return "bid" if side == BUY else "ask"


def plan(snap: Snapshot, p: MarketMakerParams) -> Plan:
    notes: list[str] = []
    own_by_lot: dict[int, list[OwnOrder]] = {}
    for o in sorted(snap.orders, key=lambda o: (o.lot_id, o.side, o.price_per_gram, o.order_hash)):
        own_by_lot.setdefault(o.lot_id, []).append(o)

    states: dict[int, _LotState] = {}
    for lot in sorted(snap.lots, key=lambda lot: lot.lot_id):
        product = snap.hal.get((lot.crop_id, lot.grade))
        bought = sum(f.amount for f in snap.pending if f.lot_id == lot.lot_id and f.side == BUY)
        sold = sum(f.amount for f in snap.pending if f.lot_id == lot.lot_id and f.side == SELL)
        states[lot.lot_id] = _LotState(
            lot=lot,
            product=product,
            mid=_anchor(product, snap.feed.get((lot.crop_id, lot.grade), 0)),
            days_left=lot.expiry_day - snap.day,
            position=lot.inventory_g + bought - sold,
            sellable=max(0, lot.inventory_g - sold),
            pending_any=bought > 0 or sold > 0,
            own=own_by_lot.get(lot.lot_id, []),
        )

    def quotable(st: _LotState) -> bool:
        return st.lot.book_open and st.days_left >= 0 and st.mid > 0

    bid_lots = sorted(
        (st for st in states.values() if quotable(st) and st.days_left > p.stop_buy_days),
        key=lambda st: (-st.lot.expiry_day, st.lot.lot_id),
    )[: p.max_lots]
    bid_ids = {st.lot.lot_id for st in bid_lots}

    rank = {st.lot.lot_id: i for i, st in enumerate(bid_lots)}
    budget = min(p.capital_cap_wei, snap.sim_balance, snap.sim_allowance)
    pending_cost = sum(f.cost for f in snap.pending if f.side == BUY)
    position_total = sum(max(0, st.position) for st in states.values())
    limits = _Limits(states, rank, budget, pending_cost, snap.fee_bps, p)

    # Targets per lot, trimmed to the limits as if nothing were open ...
    targets: list[_Candidate] = []
    for lot_id, st in states.items():
        if quotable(st) and st.days_left > p.hal_exit_days:
            q_bps = min(BPS, max(0, st.position) * BPS // p.inv_cap_lot_g)
            skew = q_bps * p.skew_max_bps // BPS
            valid = min(snap.day + p.order_life_days, st.lot.expiry_day)
            bids = _bid_targets(st, p, snap, skew, valid) if lot_id in bid_ids else []
            best_own_bid = bids[0].price_per_gram if bids else None
            for q in bids + _ask_targets(st, p, snap, skew, valid, best_own_bid):
                targets.append(
                    _Candidate(lot_id, q.side, q.level, q.price_per_gram, q.amount, q.valid_until_day)
                )
    trimmed, dropped = limits.apply(targets)
    notes.extend(why for _, why in dropped)

    # ... then matched against the open orders: a close enough order stays in place of its target.
    final: list[_Candidate] = []
    cancel: list[str] = []
    for lot_id, st in states.items():
        unmatched = list(st.own)
        for t in (c for c in trimmed if c.lot_id == lot_id):
            match = next((o for o in unmatched if _keep(o, t, p, snap.day)), None)
            if match is None:
                final.append(t)
                continue
            unmatched.remove(match)
            final.append(
                _Candidate(
                    lot_id,
                    t.side,
                    t.level,
                    match.price_per_gram,
                    match.remaining,
                    match.valid_until_day,
                    match.order_hash,
                )
            )
        cancel.extend(o.order_hash for o in unmatched)
    # Own orders on lots the snapshot no longer lists (expired, unknown): cancel them too.
    cancel.extend(
        o.order_hash for lot_id, orders in own_by_lot.items() if lot_id not in states for o in orders
    )

    # The limits once more over what will actually be open (kept orders keep their own prices).
    accepted, dropped = limits.apply(final)
    for c, why in dropped:
        notes.append(why)
        if c.order_hash is not None:
            cancel.append(c.order_hash)

    # Exit: the rest goes to the Hal once nothing of the lot is open or unsettled.
    hal_sales: list[HalSale] = []
    room_used: dict[tuple[int, int], int] = {}
    budget_left = snap.hal_budget
    for lot_id, st in states.items():
        if not (0 <= st.days_left <= p.hal_exit_days) or st.lot.inventory_g == 0:
            continue
        if st.own or st.pending_any:
            notes.append(f"lot {lot_id}: exit waits for its open orders and unsettled fills")
            continue
        if st.product is None or st.product.ref_price_per_gram == 0:
            notes.append(f"lot {lot_id}: the Hal does not buy this product; {st.lot.inventory_g} g left")
            continue
        key = (st.lot.crop_id, st.lot.grade)
        used = room_used.get(key, 0)
        product = HalProduct(
            st.product.ref_price_per_gram,
            st.product.daily_limit_g,
            st.product.slope_bps,
            st.product.bought_today_g + used,
        )
        grams = hal_sellable(product, st.lot.inventory_g, budget_left)
        if grams == 0:
            notes.append(f"lot {lot_id}: the Hal cannot take more today; {st.lot.inventory_g} g left")
            continue
        total = hal_total(product, grams, budget_left)
        assert total is not None
        min_price = (total // grams) * (BPS - p.hal_slippage_bps) // BPS
        hal_sales.append(HalSale(lot_id, grams, min_price, total))
        room_used[key] = used + grams
        budget_left -= total
        if grams < st.lot.inventory_g:
            notes.append(f"lot {lot_id}: the Hal takes {grams} of {st.lot.inventory_g} g today")

    final_notional = sum(c.price_per_gram * c.amount for c in accepted if c.side == BUY)
    return Plan(
        cancel=tuple(dict.fromkeys(cancel)),
        place=tuple(
            Quote(c.lot_id, c.side, c.level, c.price_per_gram, c.amount, c.valid_until_day)
            for c in accepted
            if c.order_hash is None
        ),
        keep=tuple(c.order_hash for c in accepted if c.order_hash is not None),
        hal_sales=tuple(hal_sales),
        notes=tuple(dict.fromkeys(notes)),
        budget=budget,
        buy_commitment=(buy_cost(final_notional, snap.fee_bps) if final_notional else 0) + pending_cost,
        position_g=position_total,
    )
