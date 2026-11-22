"""The consumer buyer (M7.6.2): a wholesaler or end user who needs produce, not a trader.

Each day it needs D·U(1−v, 1+v) grams of each crop it buys and will pay up to R = ref·wtp per gram,
wtp ~ U(wtp_min, wtp_max) drawn per day (default 1.00–1.15: the simulation's trader buys listings
up to 15% over the reference). Produce close to its last day is worth less to it: R falls by
`freshness_bps_per_day` for every day under `fresh_days` left.

It takes the asks with the most surplus (R − price) first, up to the day's need; when nothing is
cheap enough it may rest one bid at ref·`patience_bps` (and never above R). Many consumers with
their own R draws make a downward-sloping demand.

It never sells: what it buys is consumed. The tokens stay with it until the lot's last day (the
chain has no consumption); reports count them as consumed, not spoiled.
"""

from dataclasses import dataclass, field

from citrus.bots.common import BPS, AccountView, LotMarket, MarketView, others
from citrus.bots.traders.base import KG, Trader, TraderParams, Wish, check_ranges, position
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, SELL

RANGES: dict[str, tuple[int, int]] = {
    "daily_demand_g": (0, 100_000 * KG),
    "demand_var_bps": (0, BPS),
    "wtp_min_bps": (1, 30_000),
    "wtp_max_bps": (1, 30_000),
    "fresh_days": (0, 60),
    "freshness_bps_per_day": (0, 2_000),
    "patience_bps": (0, BPS),
    "rest": (0, 1),
}


@dataclass(frozen=True, slots=True)
class ConsumerParams:
    daily_demand_g: int = 30 * KG  # per crop
    demand_var_bps: int = 3_000
    wtp_min_bps: int = 10_000
    wtp_max_bps: int = 11_500
    fresh_days: int = 7
    freshness_bps_per_day: int = 150
    patience_bps: int = 9_700  # a resting bid at 97% of the reference
    rest: int = 1
    crops: tuple[int, ...] = ()  # crop ids it buys; empty: every crop

    def __post_init__(self) -> None:
        check_ranges(self, RANGES)
        if self.wtp_min_bps > self.wtp_max_bps:
            raise ValueError("wtp_min_bps must not exceed wtp_max_bps")


@dataclass(slots=True)
class _Day:
    day: int = -1
    need: dict[int, int] = field(default_factory=dict)  # crop -> grams still wanted today
    wtp_bps: dict[int, int] = field(default_factory=dict)  # crop -> today's willingness to pay
    seen: dict[int, int] = field(default_factory=dict)  # crop -> position at the last round


def consumer_trader_params() -> TraderParams:
    """A consumer buys to the lot's last day but one and never needs the Hal."""
    return TraderParams(
        capital_wei=20_000 * 10**18,
        max_position_lot_g=5_000 * KG,
        max_position_total_g=50_000 * KG,
        max_order_g=30 * KG,
        participation_bps=3_000,
        stop_loss_bps=BPS,  # never stops buying on a loss: it is not investing
        stop_buy_days=0,
        exit_days=0,
        hal_exit_days=0,
    )


class ConsumerBuyer(Trader):
    name = "consumer"

    def __init__(self, params: TraderParams, demand: ConsumerParams, seed: int) -> None:
        super().__init__(params, seed)
        self.demand = demand
        self.today = _Day()

    def sells_to_hal(self, lot: LotMarket, market: MarketView) -> bool:
        return False  # consumed, not sold

    def willingness(self, market: MarketView, lot: LotMarket, wtp_bps: int) -> int:
        """R for the lot: the reference times today's wtp, less for produce near its last day."""
        anchor = market.anchor(lot.crop_id, lot.grade)
        stale_days = max(0, self.demand.fresh_days - (lot.expiry_day - market.day))
        factor = max(0, BPS - stale_days * self.demand.freshness_bps_per_day)
        return anchor * wtp_bps // BPS * factor // BPS

    def _crops(self, market: MarketView) -> list[int]:
        crops = sorted({lot.crop_id for lot in market.lots})
        return [c for c in crops if not self.demand.crops or c in self.demand.crops]

    def _crop_position(self, market: MarketView, account: AccountView, crop: int) -> int:
        return sum(max(0, position(account, lot.lot_id)) for lot in market.lots if lot.crop_id == crop)

    def _roll(self, market: MarketView, account: AccountView) -> None:
        d = self.demand
        if self.today.day != market.day:
            self.today = _Day(day=market.day)
            for crop in self._crops(market):
                low, high = (
                    d.daily_demand_g * (BPS - d.demand_var_bps),
                    d.daily_demand_g * (BPS + d.demand_var_bps),
                )
                self.today.need[crop] = (
                    int(self.rng.integers(low, high + 1)) // BPS if high > low else d.daily_demand_g
                )
                self.today.wtp_bps[crop] = int(self.rng.integers(d.wtp_min_bps, d.wtp_max_bps + 1))
                self.today.seen[crop] = self._crop_position(market, account, crop)
            return
        # What it got since the last round (its position only grows: it never sells).
        for crop in list(self.today.need):
            now = self._crop_position(market, account, crop)
            got = max(0, now - self.today.seen.get(crop, now))
            self.today.need[crop] = max(0, self.today.need[crop] - got)
            self.today.seen[crop] = now

    def wishes(self, market: MarketView, account: AccountView) -> list[Wish]:
        self._roll(market, account)
        out: list[Wish] = []
        for crop in self._crops(market):
            open_buys = sum(
                o.remaining
                for o in account.orders
                if o.side == BUY
                and any(lot.lot_id == o.lot_id and lot.crop_id == crop for lot in market.lots)
            )
            need = self.today.need.get(crop, 0) - open_buys
            if need < MIN_ORDER_GRAMS:
                continue
            wtp = self.today.wtp_bps[crop]
            lots = [
                lot
                for lot in market.lots
                if lot.crop_id == crop
                and lot.book_open
                and lot.expiry_day > market.day
                and market.anchor(lot.crop_id, lot.grade) > 0
            ]
            best: tuple[int, LotMarket, int] | None = None  # (surplus per gram, lot, R)
            for lot in lots:
                r = self.willingness(market, lot, wtp)
                own = [o for o in account.orders if o.lot_id == lot.lot_id]
                asks = others(lot.asks, own, SELL)
                if asks and asks[0].price_per_gram <= r:
                    surplus = r - asks[0].price_per_gram
                    if (
                        best is None
                        or surplus > best[0]
                        or (surplus == best[0] and lot.lot_id < best[1].lot_id)
                    ):
                        best = (surplus, lot, r)
            if best is not None:
                _, lot, r = best
                out.append(Wish(lot.lot_id, BUY, r, need, True, f"needs {need} g, pays up to {r}"))
                continue
            if self.demand.rest and lots and not open_buys:
                lot = max(lots, key=lambda x: (x.expiry_day, -x.lot_id))  # the freshest
                r = self.willingness(market, lot, wtp)
                bid = min(r, market.anchor(lot.crop_id, lot.grade) * self.demand.patience_bps // BPS)
                out.append(Wish(lot.lot_id, BUY, bid, need, False, "resting bid"))
        return out
