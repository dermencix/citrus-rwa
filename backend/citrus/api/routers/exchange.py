"""Spot exchange (M7.4, ADR-0009): order intake, cancels and reads.

The engine (`engine/`) holds the orders; the API checks an order against the indexed chain state
(`citrus.exchange.checks`) and forwards it. The API still sends no transactions and writes no
table: the engine logs what it accepts, `citrus settle` settles the fills.
"""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import func, select

from citrus.api import schemas
from citrus.api.deps import UINT256_MAX, CurrentUser, Db, DeploymentDep, IdPath, SettingsDep, scenario, today
from citrus.api.paging import PageDep
from citrus.api.views import normalize_address
from citrus.config import Settings, get_settings
from citrus.db.models import SpotFill, SpotOrderState
from citrus.domain.calendar import day_to_date
from citrus.exchange import marketdata
from citrus.exchange.checks import Context, check_order, committed_fill, fee_bps
from citrus.exchange.engine_client import EngineClient, EngineError
from citrus.exchange.metrics.live import live_quality, market_maker_address
from citrus.exchange.order import BUY, SELL, Order

router = APIRouter(prefix="/exchange", tags=["exchange"])

HASH_PATTERN = r"^0x[0-9a-fA-F]{64}$"
UNPULLED_PAGE = 1_000


def get_engine_client(settings: Annotated[Settings, Depends(get_settings)]) -> EngineClient:
    return EngineClient(settings.engine_url, settings.engine_timeout_seconds)


EngineDep = Annotated[EngineClient, Depends(get_engine_client)]


def _engine_failure(exc: EngineError) -> HTTPException:
    code = status.HTTP_503_SERVICE_UNAVAILABLE if exc.status == 503 else status.HTTP_422_UNPROCESSABLE_CONTENT
    if exc.status in (400, 404):
        code = exc.status
    return HTTPException(code, {"code": exc.code, "message": exc.message})


def _unpulled(db: Any, engine: EngineClient) -> list[dict[str, Any]]:
    """The engine's fills the operator has not pulled into `spot_fills` yet (none while it runs;
    all of an outage's). They are commitments like the pulled ones (M7.6.4)."""
    last = db.scalar(select(func.max(SpotFill.fill_id)))
    out: list[dict[str, Any]] = []
    while True:
        page = engine.fills(after=None if last is None else int(last), limit=UNPULLED_PAGE)
        out += page
        if len(page) < UNPULLED_PAGE:
            return out
        last = int(page[-1]["fill_id"])


def _settlement(deployment: Any) -> str:
    address = deployment.addresses.get("CitrusSpotSettlement")
    if address is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no CitrusSpotSettlement in the deployment")
    return address.lower()


def _order_out(db: Db, o: dict[str, Any]) -> schemas.SpotOrderOut:
    order = o["order"]
    chain = db.get(SpotOrderState, o["order_hash"])
    return schemas.SpotOrderOut(
        order_hash=o["order_hash"],
        status=o["status"],
        seq=int(o["seq"]),
        filled=int(o["filled"]),
        remaining=int(o["remaining"]),
        trader=order["trader"],
        side=int(order["side"]),
        lot_id=int(order["lotId"]),
        amount=int(order["amount"]),
        price_per_gram=order["pricePerGram"],
        valid_until_day=int(order["validUntilDay"]),
        post_only=bool(order["postOnly"]),
        epoch=str(order["epoch"]),
        salt=str(order["salt"]),
        settled=chain.filled if chain else 0,
        cancelled_on_chain=bool(chain and chain.cancelled),
    )


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def place_order(
    body: schemas.PlaceSpotOrderIn,
    db: Db,
    settings: SettingsDep,
    deployment: DeploymentDep,
    engine: EngineDep,
) -> schemas.PlacedSpotOrderOut:
    """A signed limit order. The signature is the authorization; balance, approval, lot and epoch
    are checked against the indexed chain, then the engine matches it."""
    o = body.order
    order = Order(
        trader=normalize_address(o.trader),
        side=o.side,
        lot_id=int(o.lotId),
        amount=int(o.amount),
        price_per_gram=int(o.pricePerGram),
        valid_until_day=o.validUntilDay,
        epoch=int(o.epoch),
        salt=int(o.salt),
        post_only=o.postOnly,
    )
    if (
        max(order.lot_id, order.amount, order.price_per_gram, order.salt) > UINT256_MAX
        or order.epoch >= 2**64
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": "out_of_range", "message": ""})
    signature = bytes.fromhex(body.signature[2:])
    # The fee the chain charges (projected FeeSet), as settlement will (M7 review).
    fee, _ = fee_bps(db, settings.exchange_fee_bps)
    ctx = Context(deployment.chain_id, _settlement(deployment), today(db), fee)
    try:
        open_orders = engine.orders(order.trader.lower())
        order_hash, rejection = check_order(db, ctx, order, signature, open_orders, _unpulled(db, engine))
        if rejection is not None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": rejection.code, "message": rejection.message}
            )
        applied = engine.place_order(order, signature)
    except EngineError as exc:
        raise _engine_failure(exc) from exc
    return schemas.PlacedSpotOrderOut(order_hash=order_hash, seq=applied["seq"], events=applied["events"])


@router.post("/orders/{order_hash}/cancel")
def cancel_order(
    order_hash: Annotated[str, Path(pattern=HASH_PATTERN)], user: CurrentUser, db: Db, engine: EngineDep
) -> schemas.SpotOrderOut:
    """Cancels an open order in the engine; only its trader (SIWE session) may. Cancelling on
    chain (`CitrusSpotSettlement.cancel`) needs no one."""
    h = order_hash.lower()
    try:
        current = engine.order(h)
        if current is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown order")
        if current["order"]["trader"] != user:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "only the order's trader may cancel it")
        engine.cancel(h)
        after = engine.order(h)
    except EngineError as exc:
        raise _engine_failure(exc) from exc
    assert after is not None
    return _order_out(db, after)


@router.get("/orders")
def list_orders(
    trader: str,
    db: Db,
    engine: EngineDep,
    state: Annotated[str, Query(pattern=r"^(open|all)$")] = "open",
) -> list[schemas.SpotOrderOut]:
    try:
        orders = engine.orders(normalize_address(trader), open_only=state == "open")
    except EngineError as exc:
        raise _engine_failure(exc) from exc
    return [_order_out(db, o) for o in orders]


@router.get("/orders/{order_hash}")
def get_order(
    order_hash: Annotated[str, Path(pattern=HASH_PATTERN)], db: Db, engine: EngineDep
) -> schemas.SpotOrderOut:
    try:
        o = engine.order(order_hash.lower())
    except EngineError as exc:
        raise _engine_failure(exc) from exc
    if o is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown order")
    return _order_out(db, o)


def _market_maker_levels(engine: EngineClient, mm: str | None, lot_id: int) -> dict[tuple[int, int], int]:
    """(side, price per gram) -> grams of the market maker's open orders on the lot (M8.6)."""
    if mm is None:
        return {}
    out: dict[tuple[int, int], int] = {}
    for o in engine.orders(mm, open_only=True):
        order = o["order"]
        if int(order["lotId"]) == lot_id and int(o["remaining"]) > 0:
            key = (int(order["side"]), int(order["pricePerGram"]))
            out[key] = out.get(key, 0) + int(o["remaining"])
    return out


@router.get("/books/{lot_id}")
def book(
    lot_id: IdPath, db: Db, engine: EngineDep, depth: Annotated[int, Query(ge=1, le=200)] = 20
) -> schemas.SpotBookOut:
    try:
        b = engine.book(lot_id, depth)
        mm = _market_maker_levels(engine, market_maker_address(db), lot_id) if b is not None else {}
    except EngineError as exc:
        raise _engine_failure(exc) from exc
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no book for this lot")

    def levels(raw: list[dict[str, Any]], side: int) -> list[schemas.SpotLevelOut]:
        return [
            schemas.SpotLevelOut(
                price_per_gram=lv["price_per_gram"],
                grams=int(lv["grams"]),
                orders=lv["orders"],
                # Never more than the level: the two engine reads are not one snapshot.
                mm_grams=min(int(lv["grams"]), mm.get((side, int(lv["price_per_gram"])), 0)),
            )
            for lv in raw
        ]

    return schemas.SpotBookOut(
        lot_id=int(b["lot_id"]),
        open=b["open"],
        expiry_day=b["expiry_day"],
        day=b["day"],
        last_seq=b["last_seq"],
        bids=levels(b["bids"], BUY),
        asks=levels(b["asks"], SELL),
    )


@router.get("/fee")
def fee(db: Db, settings: SettingsDep) -> schemas.ExchangeFeeOut:
    """The taker fee in force: what settlement charges, what the order checks reserve, what the
    engine previews. The web and the bots read it here (M7 review)."""
    bps, source = fee_bps(db, settings.exchange_fee_bps)
    return schemas.ExchangeFeeOut(fee_bps=bps, source=source)


@router.get("/fills")
def fills(
    db: Db,
    page: PageDep,
    lot: Annotated[int | None, Query(ge=0, le=UINT256_MAX)] = None,
    trader: str | None = None,
) -> list[schemas.SpotFillOut]:
    """Fills of the engine and their settlement (`spot_fills`, written by `citrus settle`)."""
    query = select(SpotFill)
    if lot is not None:
        query = query.where(SpotFill.lot_id == lot)
    if trader is not None:
        who = normalize_address(trader)
        query = query.where((SpotFill.buyer == who) | (SpotFill.seller == who))
    if (after := page.after_id()) is not None:
        query = query.where(SpotFill.fill_id > after)
    rows = page.take(
        db.scalars(query.order_by(SpotFill.fill_id).limit(page.fetch)).all(), lambda f: str(f.fill_id)
    )
    # The order checks' rule (M7 review P2): which of these still count against their traders.
    ids = [f.fill_id for f in rows]
    committed = set(
        db.scalars(select(SpotFill.fill_id).where(SpotFill.fill_id.in_(ids), committed_fill())) if ids else ()
    )
    return [
        schemas.SpotFillOut(
            fill_id=f.fill_id,
            lot_id=f.lot_id,
            maker_hash=f.maker_hash,
            taker_hash=f.taker_hash,
            maker_side=f.maker_side,
            buyer=f.buyer,
            seller=f.seller,
            amount=f.amount,
            price_per_gram=str(int(f.price_per_gram)),
            fee_preview=str(int(f.fee_preview)),
            status=f.status,  # type: ignore[arg-type]
            tx_hash=f.tx_hash,
            error_name=f.error_name,
            culprit=f.culprit,
            committed=f.fill_id in committed,
        )
        for f in rows
    ]


@router.get("/metrics")
def metrics(
    db: Db,
    days: Annotated[int, Query(ge=0, le=3_650)] = 7,
    crop: Annotated[int | None, Query(ge=0, le=65_535)] = None,
    grade: Annotated[int | None, Query(ge=0, le=255)] = None,
    lot: Annotated[int | None, Query(ge=0, le=UINT256_MAX)] = None,
) -> schemas.ExchangeMetricsOut:
    """Market quality (M7.6.3) of the last `days` sim days (0: all): from the engine's log and the
    operator's fills; works without the engine. Products, then lots; filtered by crop, grade, lot."""
    _, out = live_quality(db, today=today(db), days=days or None, now=datetime.now(UTC))
    out["products"] = [
        p
        for p in out["products"]
        if (crop is None or p["crop_id"] == crop) and (grade is None or p["grade"] == grade)
    ]
    out["lots"] = [x for x in out["lots"] if lot is None or x["lot_id"] == lot]
    return schemas.ExchangeMetricsOut.model_validate(out)


# ---------------------------------------------------------------------------- M8.1 market data


class _Market:
    """The exchange's trades for the terminal (ADR-0012): the engine's log replayed (the same tape
    as the measures), statuses from `spot_fills`, marketing years from the lots' seasons. Up to
    today; works without the engine."""

    def __init__(self, db: Any) -> None:
        from citrus.db.models import Actor, HarvestReport, Season
        from citrus.exchange.metrics.live import live_trades

        years = db.execute(
            select(HarvestReport.lot_id, func.min(Season.marketing_year))
            .join(Season, Season.season_id == HarvestReport.season_id)
            .where(HarvestReport.lot_id.is_not(None))
            .group_by(HarvestReport.lot_id)
        ).all()
        self.today = today(db)
        self.years: dict[int, int] = {int(lot): int(year) for lot, year in years}
        rows = marketdata.trade_rows(live_trades(db), self.years)
        self.rows = marketdata.select(rows, until_day=self.today)
        sc = scenario(db)
        self.start = sc.start_date if sc else None
        actors = list(db.scalars(select(Actor)))
        self.labels = {a.address.lower(): a.label for a in actors}
        self.kinds: dict[str, schemas.ActorKind | None] = {
            a.address.lower(): schemas.actor_kind(a.kind) for a in actors
        }

    def date(self, day: int) -> str | None:
        return day_to_date(self.start, day).isoformat() if self.start else None

    def candle(self, c: marketdata.Candle) -> schemas.CandleOut:
        return schemas.CandleOut(
            day=c.day,
            date=self.date(c.day),
            open=str(c.open),
            high=str(c.high),
            low=str(c.low),
            close=str(c.close),
            vwap=str(c.vwap),
            volume=c.volume,
            notional=str(c.notional),
            trades=c.trades,
            lots=c.lots,
            pending=c.pending,
        )


def _subject(db: Any, lot: int | None, crop: int | None, grade: int | None) -> Any:
    """A lot (returned), or a product (crop and grade; None returned); 404 for an unknown lot."""
    from citrus.db.models import Lot

    product = crop is not None and grade is not None
    if (lot is None) != product or (lot is not None and (crop, grade) != (None, None)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give either lot, or crop and grade")
    if lot is None:
        return None
    info = db.get(Lot, lot)
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such lot")
    return info


LotQuery = Annotated[int | None, Query(ge=0, le=UINT256_MAX)]
CropQuery = Annotated[int | None, Query(ge=0, le=65_535)]
GradeQuery = Annotated[int | None, Query(ge=0, le=255)]
YearQuery = Annotated[int | None, Query(ge=0, le=9_999)]


@router.get("/candles")
def candles(
    db: Db,
    lot: LotQuery = None,
    crop: CropQuery = None,
    grade: GradeQuery = None,
    year: YearQuery = None,
    interval: schemas.Interval = "day",
) -> schemas.CandlesOut:
    """OHLCV of a lot, or of a product (crop, grade and, optionally, marketing year: the index's
    candles), by sim day, week or month (ADR-0012). Only periods with a trade; busted fills left
    out, pending ones counted."""
    info = _subject(db, lot, crop, grade)
    m = _Market(db)
    rows = marketdata.select(m.rows, lot=lot, crop=crop, grade=grade, year=year)
    if info is not None:
        crop, grade, year = int(info.crop_id), int(info.grade), m.years.get(int(info.lot_id))
    return schemas.CandlesOut(
        interval=interval,
        today=m.today,
        lot_id=lot,
        crop_id=crop,
        grade=grade,
        marketing_year=year,
        candles=[m.candle(c) for c in marketdata.candles(rows, interval, m.start)],
    )


@router.get("/trades")
def trades(
    db: Db,
    page: PageDep,
    lot: LotQuery = None,
    crop: CropQuery = None,
    grade: GradeQuery = None,
    year: YearQuery = None,
) -> list[schemas.SpotTradeOut]:
    """The engine's matches of a lot or a product in engine order (busted ones left out), settled
    or pending, with the actors' labels; keyset pages by `fill_id`."""
    _subject(db, lot, crop, grade)
    m = _Market(db)
    after = page.after_id()
    rows = [
        r
        for r in marketdata.select(m.rows, lot=lot, crop=crop, grade=grade, year=year)
        if after is None or r.fill_id > after
    ]
    kept = page.take(sorted(rows, key=lambda r: r.fill_id), lambda r: str(r.fill_id))
    return [
        schemas.SpotTradeOut(
            fill_id=r.fill_id,
            lot_id=r.lot_id,
            crop_id=r.crop_id,
            grade=r.grade,
            marketing_year=r.marketing_year,
            day=r.day,
            date=m.date(r.day),
            seq=r.seq,
            price_per_gram=str(r.price),
            amount=r.amount,
            taker_side=0 if r.taker_side == 0 else 1,
            buyer=r.buyer,
            seller=r.seller,
            buyer_label=m.labels.get(r.buyer.lower()),
            seller_label=m.labels.get(r.seller.lower()),
            buyer_kind=m.kinds.get(r.buyer.lower()),
            seller_kind=m.kinds.get(r.seller.lower()),
            status="settled" if r.status == marketdata.SETTLED else "pending",
        )
        for r in kept
    ]


@router.get("/index")
def product_index(db: Db, interval: schemas.Interval = "day") -> schemas.ExchangeIndexOut:
    """The product index of every product (crop, grade, marketing year): per period, the VWAP of
    all its lots' trades, with volume and the number of trades and lots (ADR-0012)."""
    m = _Market(db)
    return schemas.ExchangeIndexOut(
        interval=interval,
        today=m.today,
        products=[
            schemas.ProductIndexOut(
                crop_id=crop, grade=grade, marketing_year=year, points=[m.candle(c) for c in points]
            )
            for (crop, grade, year), points in marketdata.index(m.rows, interval, m.start).items()
        ],
    )


# ---------------------------------------------------------------------------- M8.6 what the bots see

SIGNAL_PRESETS = ("fundamentalist", "chartist", "informed")


@router.get("/signals")
def signals(
    lot: Annotated[int, Query(ge=0, le=UINT256_MAX)], db: Db, engine: EngineDep
) -> schemas.BotSignalsOut:
    """What the exchange's bots see of a lot today, with the bots' own rules (M8.6, ADR-0012):
    the trader presets' expectation before their noise, and the market maker's quoting centre.
    Read from the indexed state and the engine's book (`api/market_view.py`)."""
    from citrus.api.market_view import lot_view
    from citrus.bots.common import BPS
    from citrus.bots.params import MarketMakerParams
    from citrus.bots.traders.base import mid_price
    from citrus.bots.traders.heterogeneous import PRESETS, expectation
    from citrus.db.models import Lot

    row = db.get(Lot, lot)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown lot")
    day = today(db)
    view = lot_view(db, engine, row, day)
    market, lm = view.market, view.lot
    anchor = market.anchor(lm.crop_id, lm.grade)
    product = market.hal.get((lm.crop_id, lm.grade))
    window = PRESETS["chartist"].trend_days
    out = schemas.BotSignalsOut(
        lot_id=lot,
        day=day,
        available=False,
        engine_up=view.engine_up,
        book_open=lm.book_open,
        trades_seen=len(lm.trades),
        history_days=sum(1 for d, _ in market.history.get((lm.crop_id, lm.grade), ()) if d > day - window),
        trend_window_days=window,
        forecast_bps=market.forecast_bps.get((lm.crop_id, lm.grade)),
    )
    if anchor <= 0:
        out.reason = "no_anchor"
        return out
    out.anchor = str(anchor)
    out.anchor_source = "hal" if product is not None and product.ref_price_per_gram > 0 else "feed"
    p = mid_price(lm, anchor)
    out.mid = str(p)
    out.mid_source = "book" if lm.bids and lm.asks else "trade" if lm.trades else "anchor"
    if lm.expiry_day < day:
        out.reason = "lot_closed"
        return out
    out.available = True
    for name in SIGNAL_PRESETS:
        v = PRESETS[name]
        e = expectation(v, market, lm)
        signal = e.signal * BPS
        trades = abs(signal) >= v.min_edge_bps and e.signal != 0
        out.strategies.append(
            schemas.BotSignalOut(
                strategy=name,  # type: ignore[arg-type]  # one of SIGNAL_PRESETS
                fundamental=str(e.fundamental),
                trend_bps_per_day=round(e.trend_per_day * BPS, 2),
                fundamental_bps=round(e.fundamental_term / e.weights * BPS, 2),
                chartist_bps=round(e.chartist_term / e.weights * BPS, 2),
                signal_bps=round(signal, 2),
                min_edge_bps=v.min_edge_bps,
                direction=("buy" if e.signal > 0 else "sell") if trades else "none",
            )
        )
    mm = MarketMakerParams()
    out.market_maker = schemas.MarketMakerViewOut(
        anchor=str(anchor),
        half_spread_bps=mm.half_spread_bps,
        level_step_bps=mm.level_step_bps,
        levels=mm.levels,
    )
    return out
