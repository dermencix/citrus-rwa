"""The heterogeneous trader (M7.6.2), after Chiarella & Iori (2002) and Chiarella, Iori & Perelló
(2009): one price view with a fundamental, a chartist and a noise component, mixed by weights.

    r = (w_f·(F − p)/p + w_c·trend·h + w_n·ε) / (w_f + w_c + w_n),   ε ~ N(0, sigma)
    p̂ = p·exp(r)

* p: the lot's mid (else the last trade, else the reference price);
* F: the fundamental value: the reference price (the Hal's, else the feed's), or for the
  `informed` preset the M6.1 median forecast applied to it (falls back to the reference);
* trend: the average daily log change of the reference over the last `trend_days` days and of the
  lot's recent trades; h = `horizon_days`;
* when |r| ≥ `min_edge_bps` the trader buys (r > 0) at p̂·(1 − k) or sells (r < 0, only what it
  holds) at p̂·(1 + k), k ~ U(0, k_max): an order that crosses the other side takes, one that does
  not rests in the book.

ZI-C (Gode & Sunder 1993): when `constrained`, a buy is never above the trader's value
F·`max_buy_bps` and a sell never below its cost F·`min_sell_bps` (and never below the Hal, which the
shared limits enforce for everyone). The presets are weight settings of the same trader.
"""

import math
from dataclasses import dataclass, replace
from typing import Any

from citrus.bots.common import BPS, AccountView, LotMarket, MarketView, others
from citrus.bots.traders.base import Trader, TraderParams, Wish, check_ranges, mid_price, uniform_grams
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, SELL

RANGES: dict[str, tuple[int, int]] = {
    "w_fundamental": (0, BPS),
    "w_chartist": (0, BPS),
    "w_noise": (0, BPS),
    "sigma_bps": (0, 5_000),
    "k_max_bps": (0, 2_000),
    "horizon_days": (1, 60),
    "trend_days": (2, 60),
    "min_edge_bps": (0, 2_000),
    "max_buy_bps": (1, 30_000),
    "min_sell_bps": (0, 30_000),
    "constrained": (0, 1),
    "informed": (0, 1),
    "role": (0, 2),
}


@dataclass(frozen=True, slots=True)
class HeterogeneousParams:
    w_fundamental: int = 0
    w_chartist: int = 0
    w_noise: int = BPS
    sigma_bps: int = 300  # noise: one standard deviation of the expected change
    k_max_bps: int = 200  # how far inside its expectation the order is priced (at most)
    horizon_days: int = 5  # the chartist's trend is extrapolated this far
    trend_days: int = 5
    min_edge_bps: int = 0  # no order unless the expected change is at least this
    max_buy_bps: int = 11_500  # ZI-C value: never buy above F·1.15 (the simulation trader's limit)
    min_sell_bps: int = 0  # ZI-C cost: never sell below F·this (0: the Hal floor only)
    constrained: int = 1  # 0: ZI-U (no value or cost constraint; the Hal floor still holds)
    informed: int = 0  # 1: F is the M6.1 forecast where there is one
    role: int = 0  # 0: buys and sells; 1: only buys; 2: only sells (an induced-value experiment)

    def __post_init__(self) -> None:
        check_ranges(self, RANGES)
        if self.w_fundamental + self.w_chartist + self.w_noise == 0:
            raise ValueError("at least one weight must be positive")


PRESETS: dict[str, HeterogeneousParams] = {
    # Gode–Sunder ZI-C around the reference: the expectation is pure noise.
    "noise": HeterogeneousParams(w_noise=BPS, sigma_bps=300, k_max_bps=200),
    # Trades when the book strays from the reference by more than 2%.
    "fundamentalist": HeterogeneousParams(
        w_fundamental=BPS, w_noise=1_000, sigma_bps=100, k_max_bps=50, min_edge_bps=200
    ),
    # Follows the trend of the last 4 days, 5 days ahead.
    "chartist": HeterogeneousParams(
        w_chartist=BPS,
        w_noise=1_000,
        sigma_bps=100,
        k_max_bps=50,
        trend_days=4,
        horizon_days=5,
        min_edge_bps=100,
    ),
    # A fundamentalist whose value is the M6.1 forecast.
    "informed": HeterogeneousParams(
        w_fundamental=BPS, w_noise=500, sigma_bps=50, k_max_bps=50, min_edge_bps=200, informed=1
    ),
}


def trend_per_day(market: MarketView, crop_id: int, grade: int, trades: tuple[int, ...], days: int) -> float:
    """Average daily log change of the reference (last `days` days) and of the recent trades."""
    signals: list[float] = []
    history = [(d, p) for d, p in market.history.get((crop_id, grade), ()) if d > market.day - days and p > 0]
    if len(history) >= 2 and history[-1][0] > history[0][0]:
        signals.append(math.log(history[-1][1] / history[0][1]) / (history[-1][0] - history[0][0]))
    recent = [p for p in trades[-days:] if p > 0]
    if len(recent) >= 2:
        signals.append(math.log(recent[-1] / recent[0]) / (len(recent) - 1))
    return sum(signals) / len(signals) if signals else 0.0


@dataclass(frozen=True, slots=True)
class Expectation:
    """The deterministic part of the trader's view of one lot (M8.6: what the terminal shows as
    "what the bots see"); `wishes` adds the noise ε and the margin k to exactly these terms."""

    anchor: int  # the reference price (the Hal's, else the fresh feed's)
    fundamental: int  # F: the anchor, or for `informed` the forecast applied to it
    mid: int  # p: the book mid, else the last trade, else the anchor
    trend_per_day: float
    fundamental_term: float  # w_f·(F − p)/p
    chartist_term: float  # w_c·trend·h
    weights: int  # w_f + w_c + w_n

    @property
    def signal(self) -> float:
        """r without the noise: the expected log change the weights give F and the trend."""
        return (self.fundamental_term + self.chartist_term) / self.weights


def fundamental_value(view: HeterogeneousParams, market: MarketView, crop_id: int, grade: int) -> int:
    anchor = market.anchor(crop_id, grade)
    change = market.forecast_bps.get((crop_id, grade)) if view.informed else None
    return anchor if change is None else anchor * (BPS + change) // BPS


def expectation(view: HeterogeneousParams, market: MarketView, lot: LotMarket) -> Expectation:
    """The trader's view of a lot before the noise; the lot must have an anchor."""
    anchor = market.anchor(lot.crop_id, lot.grade)
    fundamental = fundamental_value(view, market, lot.crop_id, lot.grade)
    p = mid_price(lot, anchor)
    trend = trend_per_day(market, lot.crop_id, lot.grade, lot.trades, view.trend_days)
    return Expectation(
        anchor=anchor,
        fundamental=fundamental,
        mid=p,
        trend_per_day=trend,
        fundamental_term=view.w_fundamental * (fundamental - p) / p,
        chartist_term=view.w_chartist * trend * view.horizon_days,
        weights=view.w_fundamental + view.w_chartist + view.w_noise,
    )


class HeterogeneousTrader(Trader):
    name = "trader"

    def __init__(self, params: TraderParams, view: HeterogeneousParams, seed: int) -> None:
        super().__init__(params, seed)
        self.view = view

    def fundamental(self, market: MarketView, crop_id: int, grade: int) -> int:
        return fundamental_value(self.view, market, crop_id, grade)

    def wishes(self, market: MarketView, account: AccountView) -> list[Wish]:
        v = self.view
        lots = [
            lot
            for lot in sorted(market.lots, key=lambda x: x.lot_id)
            if lot.book_open and lot.expiry_day >= market.day and market.anchor(lot.crop_id, lot.grade) > 0
        ]
        if not lots:
            return []
        lot = lots[int(self.rng.integers(len(lots)))]
        e = expectation(v, market, lot)
        fundamental, p = e.fundamental, e.mid
        eps = float(self.rng.normal(0.0, v.sigma_bps / BPS)) if v.sigma_bps else 0.0
        k = float(self.rng.uniform(0.0, v.k_max_bps / BPS)) if v.k_max_bps else 0.0
        grams = uniform_grams(self.rng, MIN_ORDER_GRAMS, self.base.max_order_g)
        # The same terms in the same order as before the split (M8.6): bit for bit the same r.
        r = (e.fundamental_term + e.chartist_term + v.w_noise * eps) / e.weights
        if abs(r) * BPS < v.min_edge_bps or r == 0:
            return []
        expected = p * math.exp(r)
        own = [o for o in account.orders if o.lot_id == lot.lot_id]
        if r > 0:
            if v.role == 2:
                return []
            limit = int(expected * (1 - k))
            if v.constrained:
                limit = min(limit, fundamental * v.max_buy_bps // BPS)
            asks = others(lot.asks, own, SELL)
            take = bool(asks) and limit >= asks[0].price_per_gram
            return [Wish(lot.lot_id, BUY, limit, grams, take, f"r={r:+.4f}")]
        if v.role == 1 or account.held(lot.lot_id) < MIN_ORDER_GRAMS:
            return []
        limit = math.ceil(expected * (1 + k))
        if v.constrained:
            limit = max(limit, fundamental * v.min_sell_bps // BPS)
        bids = others(lot.bids, own, BUY)
        take = bool(bids) and limit <= bids[0].price_per_gram
        return [Wish(lot.lot_id, SELL, limit, grams, take, f"r={r:+.4f}")]


def make_heterogeneous(
    preset: str, overrides: dict[str, Any], params: TraderParams, seed: int
) -> HeterogeneousTrader:
    if preset not in PRESETS:
        raise ValueError(f"unknown trader preset {preset!r}; choose from {', '.join(PRESETS)}")
    view = replace(PRESETS[preset], **overrides)
    trader = HeterogeneousTrader(params, view, seed)
    trader.name = preset
    return trader
