"""What a bot sees (M7.6): the market, read once per round for every bot, and each bot's account.

The indexed state comes through the API (clock, lots, portfolio, the engine's books and orders,
fills, feed history, the M6.1 forecast). From the chain only what is not indexed or must be current:
the Hal's products, quota and budget, the feed's freshness, SIM allowances and balances.
"""

from collections import deque
from collections.abc import Iterable
from typing import Any

from web3 import Web3

from citrus.bots.client import ApiClient
from citrus.bots.common import (
    BPS,
    AccountView,
    HalProduct,
    Level,
    LotMarket,
    MarketView,
    OwnOrder,
    PendingFill,
)
from citrus.chain.registry import Registry, call
from citrus.exchange.order import BUY, SELL

BOOK_DEPTH = 100
PENDING = ("matched", "sending")
FINAL = ("settled", "busted")
TRADES_KEPT = 50  # recent settled trade prices kept per lot
FEED_HISTORY = 60  # feed reports read for the reference history


def _levels(raw: list[dict[str, Any]]) -> tuple[Level, ...]:
    return tuple(Level(int(lv["price_per_gram"]), int(lv["grams"])) for lv in raw)


# The pure parts of the reading, shared with the API's view of the same market (M8.6,
# `citrus/api/market_view.py`): the terminal shows what the bots see from the same rules.


def history_from(
    recent: Iterable[dict[str, Any]], products: Iterable[tuple[int, int]]
) -> dict[tuple[int, int], tuple[tuple[int, int], ...]]:
    """The feed's recent reports per product, oldest first (one per day: the last of the day)."""
    out: dict[tuple[int, int], dict[int, int]] = {p: {} for p in products}
    for r in sorted(recent, key=lambda r: (int(r["day"]), int(r["block_number"]))):
        key = (int(r["crop_id"]), int(r["grade"]))
        if key in out:
            out[key][int(r["day"])] = int(r["price_per_gram"])
    return {k: tuple(sorted(v.items())) for k, v in out.items() if v}


def forecast_change_bps(fc: dict[str, Any] | None, horizon_weeks: int) -> int | None:
    """The M6.1 median forecast at the horizon as a change from the origin price (bps); None when
    there is no forecast."""
    if not fc or not fc.get("available") or not fc.get("origin_price_per_gram"):
        return None
    origin = int(fc["origin_price_per_gram"])
    points = [p for p in fc.get("points", []) if int(p["horizon"]) <= horizon_weeks]
    if origin <= 0 or not points:
        return None
    point = max(points, key=lambda p: int(p["horizon"]))
    return (int(point["q50"]) - origin) * BPS // origin


def settled_prices(fills: Iterable[dict[str, Any]], kept: int = TRADES_KEPT) -> tuple[int, ...]:
    """Prices of the settled fills (by fill id) up to the first unfinished one, the last `kept`:
    what a `FillCursor` has read so far."""
    out: deque[int] = deque(maxlen=kept)
    for f in sorted(fills, key=lambda f: int(f["fill_id"])):
        if f["status"] not in FINAL:
            break
        if f["status"] == "settled":
            out.append(int(f["price_per_gram"]))
    return tuple(out)


class FillCursor:
    """Reads a paged fill list once: fills up to the first unfinished one are not read again."""

    def __init__(self) -> None:
        self.after: str | None = None

    def read(self, api: ApiClient, **params: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """(fills that became final since the last read, fills still pending)."""
        rows = api.get_pages("/exchange/fills", after=self.after, **params)
        finished: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        for f in rows:
            if f["status"] in FINAL:
                if not pending:
                    finished.append(f)
                    self.after = str(f["fill_id"])
                # A final fill after a pending one is read again next time (and counted then).
                continue
            pending.append(f)
        return finished, pending


class MarketReader:
    def __init__(self, api: ApiClient, registry: Registry, *, forecast_horizon_weeks: int = 2) -> None:
        self.api = api
        self.w3 = registry.w3
        self.horizon = forecast_horizon_weeks
        self.hal = registry.contract("HalBuyer")
        self.feed = registry.contract("CitrusPriceFeed")
        self._trades: dict[int, deque[int]] = {}
        self._trade_cursors: dict[int, FillCursor] = {}

    def read(self) -> MarketView:
        day = int(self.api.get("/clock")["day"])
        lots: list[LotMarket] = []
        for raw in self.api.get_pages("/lots"):
            if raw["status"] != "Active":
                continue
            lot_id = int(raw["lot_id"])
            book = self.api.get_optional(f"/exchange/books/{lot_id}", depth=BOOK_DEPTH)
            lots.append(
                LotMarket(
                    lot_id=lot_id,
                    crop_id=int(raw["crop_id"]),
                    grade=int(raw["grade"]),
                    expiry_day=int(raw["expiry_day"]),
                    book_open=bool(book and book["open"]),
                    bids=_levels(book["bids"]) if book else (),
                    asks=_levels(book["asks"]) if book else (),
                    trades=self._lot_trades(lot_id),
                )
            )
        products = sorted({(lot.crop_id, lot.grade) for lot in lots})
        hal: dict[tuple[int, int], HalProduct] = {}
        feed: dict[tuple[int, int], int] = {}
        for crop, grade in products:
            ref, limit, slope = call(self.w3, self.hal.functions.product(crop, grade))
            if int(limit) > 0:
                room = int(call(self.w3, self.hal.functions.remainingToday(crop, grade)))
                hal[(crop, grade)] = HalProduct(int(ref), int(limit), int(slope), int(limit) - room)
            if call(self.w3, self.feed.functions.isFresh(crop, grade)):
                feed[(crop, grade)] = int(call(self.w3, self.feed.functions.latest(crop, grade))[0])
        return MarketView(
            day=day,
            # The fee in force (the projected FeeSet), as the order checks and settlement use it.
            fee_bps=int(self.api.get("/exchange/fee")["fee_bps"]),
            hal_budget=int(call(self.w3, self.hal.functions.budget())),
            hal=hal,
            lots=tuple(lots),
            feed=feed,
            history=self._history(products),
            forecast_bps=self._forecasts(sorted({c for c, _ in products}), products, day),
        )

    def _lot_trades(self, lot_id: int) -> tuple[int, ...]:
        cursor = self._trade_cursors.setdefault(lot_id, FillCursor())
        kept = self._trades.setdefault(lot_id, deque(maxlen=TRADES_KEPT))
        finished, _ = cursor.read(self.api, lot=lot_id)
        kept.extend(int(f["price_per_gram"]) for f in finished if f["status"] == "settled")
        return tuple(kept)

    def _history(self, products: list[tuple[int, int]]) -> dict[tuple[int, int], tuple[tuple[int, int], ...]]:
        """The feed's reports per product, oldest first (one per day: the last of the day)."""
        return history_from(self.api.get("/feed/latest", recent=FEED_HISTORY).get("recent", []), products)

    def _forecasts(
        self, crops: list[int], products: list[tuple[int, int]], day: int
    ) -> dict[tuple[int, int], int]:
        """The M6.1 median forecast at the horizon, as a change from the origin price (bps); the
        same change for every grade of the crop. Absent when there is no forecast."""
        out: dict[tuple[int, int], int] = {}
        for crop in crops:
            fc = self.api.get_optional("/analytics/forecast", crop_id=crop, day=day)
            change = forecast_change_bps(fc, self.horizon)
            if change is None:
                continue
            for c, g in products:
                if c == crop:
                    out[(c, g)] = change
        return out


class AccountReader:
    """One bot's account. Keeps a fill cursor and the running average buy price per lot."""

    def __init__(self, api: ApiClient, registry: Registry, account: str) -> None:
        self.api = api
        self.w3 = registry.w3
        self.account = Web3.to_checksum_address(account)
        self.trader = self.account.lower()
        self.sim = registry.contract("MockSIM")
        self.harvest = registry.contract("CitrusHarvestToken")
        self.spot = registry.contract("CitrusSpotSettlement")
        self._fills = FillCursor()
        self._bought: dict[int, tuple[int, int]] = {}  # lot -> (grams bought, SIM paid) settled

    def read(self) -> AccountView:
        portfolio = self.api.get(f"/accounts/{self.trader}/portfolio")
        # Holdings: the smaller of the indexed and the chain balance. The API checks orders against
        # the indexed one; the chain is ahead of it right after the bot's own Hal sale.
        holdings = {
            int(h["lot_id"]): min(
                int(h["balance"]),
                int(call(self.w3, self.harvest.functions.balanceOf(self.account, int(h["lot_id"])))),
            )
            for h in portfolio["lots"]
        }
        sim_balance = min(
            int(portfolio["sim_balance"]), int(call(self.w3, self.sim.functions.balanceOf(self.account)))
        )
        orders = self.api.get("/exchange/orders", trader=self.trader, state="open")
        finished, pending = self._fills.read(self.api, trader=self.trader)
        self.absorb(finished)
        return AccountView(
            trader=self.trader,
            sim_balance=sim_balance,
            sim_allowance=int(call(self.w3, self.sim.functions.allowance(self.account, self.spot.address))),
            holdings={k: v for k, v in holdings.items() if v > 0},
            orders=tuple(
                OwnOrder(
                    o["order_hash"],
                    int(o["lot_id"]),
                    int(o["side"]),
                    int(o["price_per_gram"]),
                    int(o["remaining"]),
                    int(o["valid_until_day"]),
                )
                for o in orders
                if int(o["remaining"]) > 0
            ),
            pending=tuple(self.pending(f) for f in pending),
            cost_basis=self.cost_basis(),
        )

    def absorb(self, finished: list[dict[str, Any]]) -> None:
        """Adds settled buys to the running average buy price per lot."""
        for f in finished:
            if f["status"] == "settled" and f["buyer"] == self.trader:
                grams, paid = self._bought.get(int(f["lot_id"]), (0, 0))
                amount = int(f["amount"])
                self._bought[int(f["lot_id"])] = (grams + amount, paid + amount * int(f["price_per_gram"]))

    def cost_basis(self) -> dict[int, int]:
        return {lot: paid // grams for lot, (grams, paid) in self._bought.items() if grams}

    def pending(self, f: dict[str, Any]) -> PendingFill:
        """As `checks.check_order` counts it: a buy pays its value, plus the fee when it took."""
        amount, price = int(f["amount"]), int(f["price_per_gram"])
        if f["buyer"] == self.trader:
            fee = int(f["fee_preview"]) if int(f["maker_side"]) == SELL else 0
            return PendingFill(int(f["lot_id"]), BUY, amount, amount * price + fee)
        return PendingFill(int(f["lot_id"]), SELL, amount, 0)
