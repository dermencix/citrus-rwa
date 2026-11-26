"""Market quality measures (M7.6.3) on a tape. Pure; definitions and sources are in
docs/research/m7-6-3-piyasa-olcumleri.md.

Book measures are weighted by how long each state lasted (`weighting="time"`) or count every
state once (`"events"`, for clock-free comparisons). A thin book is often one-sided or empty, so a
measure that needs both sides is computed over the two-sided time only and reported with that share
and its number of observations; it is None (not zero) when nothing defines it.

Signs: a cost is positive when the trader pays it. D = +1 when the taker bought, -1 when it sold.

* quoted spread       (ask - bid) / mid
* depth within b      grams of bids at or above mid·(1 - b), of asks at or below mid·(1 + b)
* cost of Q           walking the book for Q grams: (VWAP - mid) / mid to buy, (mid - VWAP) / mid
                      to sell; their sum is the round trip (Xetra's XLM)
* effective spread    2·D·(p - m0) / m0, m0 the mid just before the taker arrived
* realized spread     2·D·(p - m_h) / m0, m_h the mid h later; price impact 2·D·(m_h - m0) / m0;
                      effective = realized + impact for every trade
* slippage            D·(VWAP - x) / x of a taker order, x = its arrival mid, best opposite price or
                      the reference
* Amihud               |log(VWAP_d / VWAP_d-1)| / SIM volume_d · 10^6 over consecutive trading days
* participant         presence: its own best bid and ask, (ask - bid) / mid within the max spread;
                      obligation (RTS 8 style, §19): the same with at least the minimum size of its
                      own at each of those prices. Measured only, nothing depends on it
"""

import math
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from citrus.exchange.metrics.tape import BookOrder, BookState, Product, Tape

BPS = 10_000
SIM = 10**18
KG = 1_000
DEFAULT_SIZES_G = (10 * KG, 50 * KG, 100 * KG)
DEFAULT_BANDS_BPS = (100, 200, 500)
# §19 (closed, ADR-0009): the market maker's RTS 8 style obligation is a measure, not a rule:
# two-sided within `max_spread_bps` (500) with at least this much of its own at each best price.
OBLIGATION_SIZE_G = 10 * KG
OBLIGATION_SHARE = 0.5  # the share of time the obligation would ask for (reports compare to it)


# ---------------------------------------------------------------------------- helpers


def weighted_percentile(values: list[tuple[float, float]], q: float) -> float | None:
    """The q-quantile (0..1) of (value, weight) pairs: the smallest value whose cumulative weight
    reaches q of the total."""
    pairs = sorted((v, w) for v, w in values if w > 0)
    total = sum(w for _, w in pairs)
    if total <= 0:
        return None
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= q * total - 1e-12:
            return v
    return pairs[-1][0]


def weighted_mean(values: Iterable[tuple[float, float]]) -> float | None:
    num = den = 0.0
    for v, w in values:
        num += v * w
        den += w
    return num / den if den > 0 else None


def percentile(values: list[float], q: float) -> float | None:
    return weighted_percentile([(v, 1.0) for v in values], q)


def side_grams_at_best(orders: tuple[BookOrder, ...]) -> int:
    if not orders:
        return 0
    best = orders[0].price
    return sum(o.remaining for o in orders if o.price == best)


def walk(orders: tuple[BookOrder, ...], grams: int) -> float | None:
    """The VWAP of taking `grams` from one side of the book (best first); None if it is too thin."""
    left, notional = grams, 0
    for o in orders:
        take = min(left, o.remaining)
        notional += take * o.price
        left -= take
        if left == 0:
            return notional / grams
    return None


def state_weights(tape: Tape, lots: set[int] | None, weighting: str) -> list[tuple[BookState, float]]:
    """Each open state with how long it lasted (or 1 per state for event weighting)."""
    by_lot: dict[int, list[BookState]] = {}
    for b in tape.books:
        if lots is None or b.lot_id in lots:
            by_lot.setdefault(b.lot_id, []).append(b)
    out: list[tuple[BookState, float]] = []
    for states in by_lot.values():
        states.sort(key=lambda s: (s.t, s.seq))
        for i, s in enumerate(states):
            if not s.open:
                continue
            if weighting == "events":
                out.append((s, 1.0))
                continue
            end = states[i + 1].t if i + 1 < len(states) else tape.end_t
            w = max(0.0, end - s.t)
            if w > 0:
                out.append((s, w))
    return out


def mid_at(states: list[BookState], t: float) -> float | None:
    """The mid of the last state at or before t (None if the book was not two-sided then)."""
    last: BookState | None = None
    for s in states:
        if s.t <= t:
            last = s
        else:
            break
    if last is None or not last.open:
        return None
    return last.mid


# ---------------------------------------------------------------------------- the result


@dataclass
class Quality:
    observed: float = 0.0  # weight observed (tape units, or states)
    two_sided_share: float | None = None
    one_sided_share: float | None = None
    empty_share: float | None = None
    spread_bps: dict[str, float | None] = field(default_factory=dict)  # mean, median, p90
    depth_best_kg: dict[str, float | None] = field(default_factory=dict)  # bid, ask
    depth_band_kg: dict[str, dict[str, float | None]] = field(default_factory=dict)  # "200": {bid, ask}
    # size in kg: {buy, sell, round_trip, fillable_share}
    cost_bps: dict[str, dict[str, float | None]] = field(default_factory=dict)
    trades: int = 0
    volume_kg: float = 0.0
    volume_sim: float = 0.0
    effective_spread_bps: float | None = None
    quoted_trades: int = 0  # trades with a two-sided book on arrival
    # horizon: {realized_bps, impact_bps, effective_bps, n}
    realized: dict[str, dict[str, float | None]] = field(default_factory=dict)
    slippage_bps: dict[str, float | None] = field(default_factory=dict)  # vs_mid, vs_best, vs_ref
    fill_ratio: float | None = None
    taker_orders: int = 0
    price_vs_ref_bps: float | None = None
    amihud: float | None = None
    maker_share: dict[str, float] = field(default_factory=dict)
    taker_share: dict[str, float] = field(default_factory=dict)
    participant_presence: float | None = None  # two-sided within max spread
    participant_obligation: float | None = None  # ... and at least the minimum size at each side
    participant_at_best: float | None = None
    latency: dict[str, dict[str, float | None]] = field(default_factory=dict)  # stage: {p50, p95, max, n}
    busted_share: float | None = None
    unsettled: int = 0

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------- the measures


def quality(
    tape: Tape,
    lots: Iterable[int] | None = None,
    *,
    horizons: Iterable[float] = (),
    sizes_g: Iterable[int] = DEFAULT_SIZES_G,
    bands_bps: Iterable[int] = DEFAULT_BANDS_BPS,
    weighting: str = "time",
    participant: str | None = None,
    max_spread_bps: int = 500,
    min_size_g: int = OBLIGATION_SIZE_G,
) -> Quality:
    if weighting not in ("time", "events"):
        raise ValueError("weighting must be time or events")
    chosen = set(lots) if lots is not None else None
    q = Quality()
    weighted = state_weights(tape, chosen, weighting)
    _book(q, weighted, list(sizes_g), list(bands_bps))
    if participant:
        _participant(q, weighted, participant, max_spread_bps, min_size_g)
    trades = [t for t in tape.trades if chosen is None or t.lot_id in chosen]
    _trades(q, tape, trades, chosen, list(horizons))
    takers = [o for o in tape.takers if (chosen is None or o.lot_id in chosen) and o.filled > 0]
    _slippage(q, takers)
    settlements = [s for s in tape.settlements if chosen is None or s.lot_id in chosen]
    _latency(q, settlements)
    return q


def _book(q: Quality, weighted: list[tuple[BookState, float]], sizes: list[int], bands: list[int]) -> None:
    total = sum(w for _, w in weighted)
    q.observed = total
    if total <= 0:
        return
    two = [(s, w) for s, w in weighted if s.bids and s.asks]
    one = sum(w for s, w in weighted if bool(s.bids) != bool(s.asks))
    two_w = sum(w for _, w in two)
    q.two_sided_share = two_w / total
    q.one_sided_share = one / total
    q.empty_share = (total - two_w - one) / total
    spreads = [((s.best_ask - s.best_bid) / s.mid * BPS, w) for s, w in two if s.mid]  # type: ignore[operator]
    q.spread_bps = {
        "mean": weighted_mean(spreads),
        "median": weighted_percentile(spreads, 0.5),
        "p90": weighted_percentile(spreads, 0.9),
    }
    q.depth_best_kg = {
        "bid": weighted_mean((side_grams_at_best(s.bids) / KG, w) for s, w in weighted),
        "ask": weighted_mean((side_grams_at_best(s.asks) / KG, w) for s, w in weighted),
    }
    for b in bands:
        bid_depth = []
        ask_depth = []
        for s, w in two:
            mid = s.mid
            assert mid is not None
            low, high = mid * (BPS - b) / BPS, mid * (BPS + b) / BPS
            bid_depth.append((sum(o.remaining for o in s.bids if o.price >= low) / KG, w))
            ask_depth.append((sum(o.remaining for o in s.asks if o.price <= high) / KG, w))
        q.depth_band_kg[str(b)] = {"bid": weighted_mean(bid_depth), "ask": weighted_mean(ask_depth)}
    for size in sizes:
        buys, sells, trips = [], [], []
        both = 0.0
        for s, w in two:
            mid = s.mid
            assert mid is not None
            vb, vs = walk(s.asks, size), walk(s.bids, size)
            if vb is not None:
                buys.append(((vb - mid) / mid * BPS, w))
            if vs is not None:
                sells.append(((mid - vs) / mid * BPS, w))
            if vb is not None and vs is not None:
                trips.append(((vb - vs) / mid * BPS, w))
                both += w
        q.cost_bps[str(size // KG)] = {
            "buy": weighted_mean(buys),
            "sell": weighted_mean(sells),
            "round_trip": weighted_mean(trips),
            "fillable_share": both / two_w if two_w > 0 else None,
        }


def _participant(
    q: Quality, weighted: list[tuple[BookState, float]], who: str, max_spread_bps: int, min_size_g: int
) -> None:
    total = sum(w for _, w in weighted)
    if total <= 0:
        return
    present = obliged = at_best = 0.0
    for s, w in weighted:
        bids = [o for o in s.bids if o.trader == who]
        asks = [o for o in s.asks if o.trader == who]
        if not bids or not asks:
            continue
        bid, ask = max(o.price for o in bids), min(o.price for o in asks)
        mid = (bid + ask) / 2
        if (ask - bid) / mid * BPS <= max_spread_bps:
            present += w
            bid_g = sum(o.remaining for o in bids if o.price == bid)
            ask_g = sum(o.remaining for o in asks if o.price == ask)
            if bid_g >= min_size_g and ask_g >= min_size_g:
                obliged += w
        if bid == s.best_bid and ask == s.best_ask:
            at_best += w
    q.participant_presence = present / total
    q.participant_obligation = obliged / total
    q.participant_at_best = at_best / total


def _trades(q: Quality, tape: Tape, trades: list[Any], lots: set[int] | None, horizons: list[float]) -> None:
    q.trades = len(trades)
    q.volume_kg = sum(t.amount for t in trades) / KG
    q.volume_sim = sum(t.amount * t.price for t in trades) / SIM
    if not trades:
        return
    states_by_lot: dict[int, list[BookState]] = {}
    for b in tape.books:
        if lots is None or b.lot_id in lots:
            states_by_lot.setdefault(b.lot_id, []).append(b)
    for states in states_by_lot.values():
        states.sort(key=lambda s: (s.t, s.seq))
    es: list[tuple[float, float]] = []
    realized: dict[float, list[tuple[float, float, float, float]]] = {h: [] for h in horizons}
    for t in trades:
        d = 1 if t.taker_side == 0 else -1
        if t.arrival_bid is None or t.arrival_ask is None:
            continue
        m0 = (t.arrival_bid + t.arrival_ask) / 2
        es.append((2 * d * (t.price - m0) / m0 * BPS, t.amount))
        for h in horizons:
            # A horizon that ends after the observed window is not known yet: carrying the last
            # mid forward would make it up (M7 review). Such trades leave this horizon out.
            if t.t + h > tape.end_t:
                continue
            mh = mid_at(states_by_lot.get(t.lot_id, []), t.t + h)
            if mh is not None:
                realized[h].append(
                    (2 * d * (t.price - mh) / m0 * BPS, 2 * d * (mh - m0) / m0 * BPS, t.amount, es[-1][0])
                )
    q.quoted_trades = len(es)
    q.effective_spread_bps = weighted_mean(es)
    for h, rows in realized.items():
        q.realized[f"{h:g}"] = {
            "realized_bps": weighted_mean((r, w) for r, _, w, _ in rows),
            "impact_bps": weighted_mean((i, w) for _, i, w, _ in rows),
            # the effective spread of the same trades: realized + impact
            "effective_bps": weighted_mean((e, w) for _, _, w, e in rows),
            "n": float(len(rows)),
        }
    with_ref = [((t.price - t.ref) / t.ref * BPS, t.amount) for t in trades if t.ref > 0]
    q.price_vs_ref_bps = weighted_mean(with_ref)
    volume = sum(t.amount for t in trades)
    makers: dict[str, int] = {}
    takers: dict[str, int] = {}
    for t in trades:
        makers[t.maker] = makers.get(t.maker, 0) + t.amount
        takers[t.taker] = takers.get(t.taker, 0) + t.amount
    q.maker_share = {k: v / volume for k, v in sorted(makers.items(), key=lambda x: (-x[1], x[0]))}
    q.taker_share = {k: v / volume for k, v in sorted(takers.items(), key=lambda x: (-x[1], x[0]))}
    # Amihud over consecutive trading days.
    by_day: dict[int, tuple[int, int]] = {}
    for t in trades:
        grams, notional = by_day.get(t.day, (0, 0))
        by_day[t.day] = (grams + t.amount, notional + t.amount * t.price)
    ratios = []
    for day, (grams, notional) in sorted(by_day.items()):
        prev = by_day.get(day - 1)
        if prev is None or notional == 0:
            continue
        vwap, prev_vwap = notional / grams, prev[1] / prev[0]
        ratios.append(abs(math.log(vwap / prev_vwap)) / (notional / SIM) * 1e6)
    q.amihud = sum(ratios) / len(ratios) if ratios else None


def _slippage(q: Quality, takers: list[Any]) -> None:
    q.taker_orders = len(takers)
    if not takers:
        return
    vs_mid, vs_best, vs_ref = [], [], []
    for o in takers:
        d = 1 if o.side == 0 else -1
        vwap = o.notional / o.filled
        if o.arrival_bid is not None and o.arrival_ask is not None:
            m0 = (o.arrival_bid + o.arrival_ask) / 2
            vs_mid.append((d * (vwap - m0) / m0 * BPS, o.filled))
        best = o.arrival_ask if o.side == 0 else o.arrival_bid
        if best:
            vs_best.append((d * (vwap - best) / best * BPS, o.filled))
        if o.ref > 0:
            vs_ref.append((d * (vwap - o.ref) / o.ref * BPS, o.filled))
    q.slippage_bps = {
        "vs_mid": weighted_mean(vs_mid),
        "vs_best": weighted_mean(vs_best),
        "vs_ref": weighted_mean(vs_ref),
    }
    q.fill_ratio = sum(o.filled for o in takers) / sum(o.amount for o in takers)


def _latency(q: Quality, settlements: list[Any]) -> None:
    done = [s for s in settlements if s.status in ("settled", "busted") and s.t_settled is not None]
    q.unsettled = sum(1 for s in settlements if s.status not in ("settled", "busted"))
    if done:
        q.busted_share = sum(1 for s in done if s.status == "busted") / len(done)
    stages = {
        "match_to_settled": [s.t_settled - s.t_match for s in done],
        "match_to_seen": [s.t_seen - s.t_match for s in done if s.t_seen is not None],
        "seen_to_sent": [s.t_sent - s.t_seen for s in done if s.t_sent is not None and s.t_seen is not None],
        "sent_to_settled": [s.t_settled - s.t_sent for s in done if s.t_sent is not None],
    }
    for name, values in stages.items():
        q.latency[name] = {
            "p50": percentile(values, 0.5),
            "p95": percentile(values, 0.95),
            "max": max(values) if values else None,
            "n": float(len(values)),
        }


def by_product(tape: Tape, **kwargs: Any) -> dict[Product, Quality]:
    """The measures of each product: its lots' states and trades together (time-weighted)."""
    out: dict[Product, Quality] = {}
    for product in tape.products():
        lots = [lot for lot in tape.lots() if tape.product_of(lot) == product]
        out[product] = quality(tape, lots, **kwargs)
    return out


def by_lot(tape: Tape, **kwargs: Any) -> dict[int, Quality]:
    return {lot: quality(tape, [lot], **kwargs) for lot in tape.lots()}
