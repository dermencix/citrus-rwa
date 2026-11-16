from fastapi import APIRouter
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, DeploymentDep, today
from citrus.api.views import listings_out, normalize_address, tree_season_out, wei
from citrus.db.models import Claimable, Listing, Lot, LotBalance, SimBalance, TreeOwnership, TreeSeason
from citrus.domain.lots import lot_status

router = APIRouter(prefix="/accounts", tags=["accounts"])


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
