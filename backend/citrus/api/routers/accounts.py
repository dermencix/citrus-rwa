from itertools import groupby

from fastapi import APIRouter
from sqlalchemy import or_, select

from citrus.api import schemas
from citrus.api.deps import Db, DeploymentDep, SettingsDep, today
from citrus.api.routers.exchange import EngineDep
from citrus.api.views import (
    fee_due_wei,
    listings_out,
    normalize_address,
    season_label,
    tree_season_out,
    wei,
)
from citrus.db.models import (
    Claimable,
    HalProduct,
    Listing,
    Lot,
    LotBalance,
    Season,
    SimBalance,
    SpotFill,
    TreeOwnership,
    TreeSeason,
)
from citrus.domain.lots import lot_status
from citrus.exchange.engine_client import EngineClient, EngineError

router = APIRouter(prefix="/accounts", tags=["accounts"])

BOOK_DEPTH = 200  # levels of bids to value a position against


@router.get("/{address}/portfolio")
def portfolio(address: str, db: Db, deployment: DeploymentDep) -> schemas.PortfolioOut:
    account = normalize_address(address)
    day = today(db)
    sim = db.get(SimBalance, account)
    holdings = db.execute(
        select(LotBalance, Lot)
        .join(Lot, Lot.lot_id == LotBalance.lot_id)
        .where(LotBalance.account == account, LotBalance.balance > 0)
        .order_by(LotBalance.lot_id)
    )
    marketplace = deployment.addresses["CitrusMarketplace"].lower()
    return schemas.PortfolioOut(
        address=account,
        sim_balance=wei(sim.balance) if sim else "0",
        trees=list(
            db.scalars(
                select(TreeOwnership.tree_id)
                .where(TreeOwnership.owner == account)
                .order_by(TreeOwnership.tree_id)
            )
        ),
        lots=[
            schemas.LotHoldingOut(
                lot_id=balance.lot_id,
                balance=balance.balance,
                status=lot_status(day, lot.expiry_day, lot.total_supply),
            )
            for balance, lot in holdings
        ],
        claimables=[
            schemas.ClaimableOut(lot_id=c.lot_id, claimable=c.claimable)
            for c in db.scalars(
                select(Claimable)
                .where(Claimable.account == account, Claimable.claimable > 0)
                .order_by(Claimable.lot_id)
            )
        ],
        beneficiary_of=[
            tree_season_out(ts)
            for ts in db.scalars(
                select(TreeSeason)
                .where(TreeSeason.beneficiary == account)
                .order_by(TreeSeason.season_id, TreeSeason.tree_id)
            )
        ],
        listings=listings_out(
            db,
            db.scalars(
                select(Listing).where(Listing.seller == account, Listing.active).order_by(Listing.listing_id)
            ).all(),
            marketplace,
            day,
        ),
    )


@router.get("/{address}/service-fees")
def service_fees(address: str, db: Db) -> list[schemas.ServiceFeeSeasonOut]:
    """The account's trees that owe a service fee (fixed-fee and hybrid seasons, M11, ADR-0013),
    per season: paid, still due or forfeited, and whether it can still be paid today."""
    account = normalize_address(address)
    day = today(db)
    rows = db.execute(
        select(TreeSeason, Season)
        .join(Season, Season.season_id == TreeSeason.season_id)
        .where(TreeSeason.beneficiary == account, TreeSeason.fee_wei > 0)
        .order_by(TreeSeason.season_id, TreeSeason.tree_id)
    ).all()
    out: list[schemas.ServiceFeeSeasonOut] = []
    for season_id, group in groupby(rows, key=lambda row: row[1].season_id):
        items = list(group)
        season = items[0][1]
        payable = season.state == "Locked" and day <= season.plan_deadline_day
        due = sum(fee_due_wei(ts) for ts, _ in items)
        paid = sum(int(ts.fee_wei) for ts, _ in items if ts.fee_payer is not None)
        out.append(
            schemas.ServiceFeeSeasonOut(
                season_id=season_id,
                label=season_label(season.marketing_year),
                state=season.state,
                producer=season.producer,
                plan_deadline_day=season.plan_deadline_day,
                fee_wei=wei(items[0][0].fee_wei),
                payable=payable,
                days_left=season.plan_deadline_day - day if payable else None,
                due_wei=wei(due),
                paid_wei=wei(paid),
                trees=[
                    schemas.ServiceFeeTreeOut(
                        tree_id=ts.tree_id,
                        fee_due_wei=wei(fee_due_wei(ts)),
                        fee_payer=ts.fee_payer,
                        forfeited_grams=ts.forfeited_grams,
                    )
                    for ts, _ in items
                ],
            )
        )
    return out


@router.get("/{address}/positions")
def positions(address: str, db: Db, settings: SettingsDep, engine: EngineDep) -> schemas.PositionsOut:
    """The account's positions per lot (M8.5, ADR-0012): held grams at average cost (a claim at
    the Hal's value that day), realized results of sales, and today's value two ways: what the
    Hal would pay and what the book's bids would. Read from the raw chain events up to the
    projection's cursor; the bids from the engine when it runs."""
    from citrus.api.positions import account_events, hal_history
    from citrus.exchange import positions as book

    account = normalize_address(address)
    day = today(db)
    lots = {int(lot.lot_id): lot for lot in db.scalars(select(Lot))}
    products = {lot_id: (int(lot.crop_id), int(lot.grade)) for lot_id, lot in lots.items()}
    held = book.positions(
        book.moves(account, account_events(db, settings.chain_id, account)),
        products,
        hal_history(db, settings.chain_id),
    )
    hal_now = {
        (int(h.crop_id), int(h.grade)): (
            int(h.ref_price_per_gram),
            int(h.daily_limit_grams),
            int(h.slope_bps),
        )
        for h in db.scalars(select(HalProduct))
    }

    out: list[schemas.PositionOut] = []
    total_cost = total_realized = total_hal = 0
    hal_complete = True
    books = _Books(engine)
    for lot_id, p in sorted(held.items()):
        lot = lots.get(lot_id)
        crop, grade = products.get(lot_id, (0, 0))
        hal_value = bid = bid_grams = None
        if p.held > 0:
            state = hal_now.get((crop, grade))
            active = lot is not None and lot_status(day, lot.expiry_day, lot.total_supply) == "Active"
            if not active:
                hal_value = 0  # the Hal refuses an expired lot (HalBuyer: LotNotActive); nothing buys it
            elif state and state[0] > 0:
                hal_value = book.hal_value(*state, p.held)
            levels = books.bids(lot_id) if active else None  # an expired lot's book is closed
            if levels is not None:
                bid, bid_grams = book.bid_value(levels, p.held)
            if hal_value is None:
                hal_complete = False
            else:
                total_hal += hal_value
        known = p.cost_known
        cost_of_bid = p.cost * bid_grams // p.held if bid_grams and p.held else 0
        out.append(
            schemas.PositionOut(
                lot_id=lot_id,
                crop_id=crop,
                grade=grade,
                lot_status=lot_status(day, lot.expiry_day, lot.total_supply) if lot else "Unknown",
                held=p.held,
                cost=str(p.cost),
                cost_known=known,
                avg_cost_per_gram=str(p.cost // p.held) if p.held > 0 and known else None,
                realized=str(p.realized),
                proceeds=str(p.proceeds),
                disposed_cost=str(p.disposed_cost),
                acquired=p.acquired,
                disposed=p.disposed,
                hal_value=None if hal_value is None else str(hal_value),
                unrealized_hal=str(hal_value - p.cost) if hal_value is not None and known else None,
                bid_value=None if bid is None else str(bid),
                bid_grams=bid_grams,
                unrealized_bid=str(bid - cost_of_bid) if bid is not None and bid_grams and known else None,
            )
        )
        total_cost += p.cost
        total_realized += p.realized
        if p.held > 0:
            hal_complete = hal_complete and known

    pending = db.scalars(
        select(SpotFill)
        .where(
            or_(SpotFill.buyer == account, SpotFill.seller == account),
            SpotFill.status.in_(("matched", "sending")),
        )
        .order_by(SpotFill.fill_id)
    )
    return schemas.PositionsOut(
        address=account,
        today=day,
        positions=out,
        totals=schemas.PositionTotalsOut(
            cost=str(total_cost),
            realized=str(total_realized),
            hal_value=str(total_hal) if hal_complete else None,
            unrealized_hal=str(total_hal - total_cost) if hal_complete else None,
        ),
        pending=[
            schemas.PendingFillOut(
                fill_id=f.fill_id,
                lot_id=f.lot_id,
                side="buy" if f.buyer == account else "sell",
                amount=f.amount,
                price_per_gram=str(int(f.price_per_gram)),
                status=f.status,
            )
            for f in pending
        ],
    )


class _Books:
    """The engine's bids per lot, asked once per request: when the engine does not answer, the
    other lots are not tried (each try would wait for the timeout)."""

    def __init__(self, engine: EngineClient) -> None:
        self.engine = engine
        self.down = False

    def bids(self, lot_id: int) -> list[tuple[int, int]] | None:
        """The lot's bids (price, grams), best first; None without a book or an engine."""
        if self.down:
            return None
        try:
            b = self.engine.book(lot_id, BOOK_DEPTH)
        except EngineError:
            self.down = True
            return None
        if b is None or not b.get("open", False):
            return None
        return [(int(lv["price_per_gram"]), int(lv["grams"])) for lv in b["bids"]]
