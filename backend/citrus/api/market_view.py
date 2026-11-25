"""What the bots see, read from the indexed state (M8.6, ADR-0012).

The bots read the market through the API and a few chain calls (`citrus/bots/reader.py`). The
terminal's "what the bots see" panel builds the same `MarketView` for one lot from the projection,
with the reader's own pure rules (`history_from`, `forecast_change_bps`, `settled_prices`):

* the Hal's product and today's purchases: `hal_products`, `hal_daily_fills` (the chain's
  `product` / `remainingToday`);
* the feed's price when fresh: `price_feed_latest` and the oracle's heartbeat (`isFresh`);
* the reference history: the feed's last reports, as `/feed/latest?recent=60`;
* the lot's settled trades: `spot_fills`, as the reader's fill cursor;
* the forecast: `/analytics/forecast` at the reader's horizon;
* the book: the engine's, as the reader reads it; without the engine there is none.

The Hal's budget and the fee are left at 0: the views the panel shows do not use them.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.bots import reader
from citrus.bots.common import HalProduct, Level, LotMarket, MarketView
from citrus.db.models import HalDailyFill, Lot, OracleConfig, PriceFeedLatest, PriceFeedReport, SpotFill
from citrus.db.models import HalProduct as HalProductRow
from citrus.exchange.engine_client import EngineClient, EngineError

FORECAST_HORIZON_WEEKS = 2  # `MarketReader`'s default


@dataclass(frozen=True, slots=True)
class LotView:
    market: MarketView
    lot: LotMarket
    engine_up: bool  # the engine answered (a lot without a book is still `book_open=False`)


def _levels(raw: list[dict[str, Any]]) -> tuple[Level, ...]:
    return tuple(Level(int(lv["price_per_gram"]), int(lv["grams"])) for lv in raw)


def lot_view(s: Session, engine: EngineClient, lot: Lot, day: int) -> LotView:
    product = (lot.crop_id, lot.grade)
    try:
        book = engine.book(lot.lot_id, reader.BOOK_DEPTH)
        engine_up = True
    except EngineError:
        book, engine_up = None, False
    fills = s.scalars(select(SpotFill).where(SpotFill.lot_id == lot.lot_id).order_by(SpotFill.fill_id))
    trades = reader.settled_prices(
        {"fill_id": f.fill_id, "status": f.status, "price_per_gram": int(f.price_per_gram)} for f in fills
    )
    market_lot = LotMarket(
        lot_id=lot.lot_id,
        crop_id=lot.crop_id,
        grade=lot.grade,
        expiry_day=lot.expiry_day,
        book_open=bool(book and book["open"]),
        bids=_levels(book["bids"]) if book else (),
        asks=_levels(book["asks"]) if book else (),
        trades=trades,
    )

    hal: dict[tuple[int, int], HalProduct] = {}
    row = s.get(HalProductRow, product)
    if row is not None and row.daily_limit_grams > 0:
        filled = s.get(HalDailyFill, (day, *product))
        bought = min(filled.grams if filled else 0, row.daily_limit_grams)
        hal[product] = HalProduct(int(row.ref_price_per_gram), row.daily_limit_grams, row.slope_bps, bought)

    feed: dict[tuple[int, int], int] = {}
    latest = s.get(PriceFeedLatest, product)
    cfg = s.get(OracleConfig, 1)
    heartbeat = cfg.heartbeat_days if cfg else None
    fresh = latest is not None and heartbeat is not None and day - latest.day <= heartbeat
    if latest is not None and latest.price_per_gram > 0 and fresh:
        feed[product] = int(latest.price_per_gram)

    reports = s.scalars(
        select(PriceFeedReport)
        .order_by(PriceFeedReport.block_number.desc(), PriceFeedReport.log_index.desc())
        .limit(reader.FEED_HISTORY)
    )
    history = reader.history_from(
        (
            {
                "crop_id": r.crop_id,
                "grade": r.grade,
                "day": r.day,
                "block_number": r.block_number,
                "price_per_gram": int(r.price_per_gram),
            }
            for r in reports
        ),
        [product],
    )

    forecast: dict[tuple[int, int], int] = {}
    change = forecast_change_bps(s, lot.crop_id, day)
    if change is not None:
        forecast[product] = change

    market = MarketView(
        day=day,
        fee_bps=0,
        hal_budget=0,
        hal=hal,
        lots=(market_lot,),
        feed=feed,
        history=history,
        forecast_bps=forecast,
    )
    return LotView(market, market_lot, engine_up)


def forecast_change_bps(s: Session, crop_id: int, day: int) -> int | None:
    """The `/analytics/forecast` answer the reader asks for, as the reader turns it into a change."""
    from fastapi import HTTPException

    from citrus.api.routers.ml import forecast

    try:
        fc = forecast(s, crop_id, day)  # the endpoint as a function: its Db is a Session
    except HTTPException:  # an unknown crop: the reader's `get_optional` sees no forecast either
        return None
    return reader.forecast_change_bps(fc.model_dump(mode="json"), FORECAST_HORIZON_WEEKS)
