from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, DeploymentDep, IdPath, today
from citrus.api.views import listing_out, wei
from citrus.db.models import Listing, Trade

router = APIRouter(tags=["market"])


@router.get("/listings")
def list_listings(db: Db, deployment: DeploymentDep, active: bool | None = None) -> list[schemas.ListingOut]:
    query = select(Listing).order_by(Listing.listing_id)
    if active is not None:
        query = query.where(Listing.active == active)
    marketplace = deployment.addresses["CitrusMarketplace"].lower()
    day = today(db)
    return [listing_out(db, listing, marketplace, day) for listing in db.scalars(query)]


@router.get("/listings/{listing_id}")
def get_listing(listing_id: IdPath, db: Db, deployment: DeploymentDep) -> schemas.ListingOut:
    listing = db.get(Listing, listing_id)
    if listing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "listing not found")
    return listing_out(db, listing, deployment.addresses["CitrusMarketplace"].lower(), today(db))


@router.get("/trades")
def list_trades(db: Db, listing: int | None = None) -> list[schemas.TradeOut]:
    query = select(Trade).order_by(Trade.block_number, Trade.log_index)
    if listing is not None:
        query = query.where(Trade.listing_id == listing)
    return [
        schemas.TradeOut(
            listing_id=t.listing_id,
            buyer=t.buyer,
            seller=t.seller,
            amount=t.amount,
            total_price=wei(t.total_price),
            fee=wei(t.fee),
            block_number=t.block_number,
            tx_hash=t.tx_hash,
        )
        for t in db.scalars(query)
    ]
