from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import or_, select, tuple_

from citrus.api import schemas
from citrus.api.deps import Db, DeploymentDep, IdPath, today
from citrus.api.paging import UINT256_MAX, PageDep
from citrus.api.views import (
    ListingStatus,
    listing_out,
    listing_status_filter,
    listings_out,
    normalize_address,
    wei,
)
from citrus.db.models import Listing, Trade

router = APIRouter(tags=["market"])


@router.get("/listings")
def list_listings(
    db: Db,
    deployment: DeploymentDep,
    page: PageDep,
    active: bool | None = None,
    listing_status: Annotated[list[ListingStatus] | None, Query(alias="status")] = None,
    asset_type: Literal["Tree", "Harvest"] | None = None,
    token: Annotated[int | None, Query(ge=0, le=UINT256_MAX)] = None,
    seller: str | None = None,
) -> list[schemas.ListingOut]:
    """`active` is the on-chain record (not filled or cancelled); `status=buyable` is what a buyer
    can take right now (see `ListingOut.status`). Ordered by listing id."""
    marketplace, day = deployment.addresses["CitrusMarketplace"].lower(), today(db)
    query = select(Listing)
    if active is not None:
        query = query.where(Listing.active == active)
    if listing_status:  # repeatable: `status=buyable&status=stale` is every alive listing
        query = query.where(or_(*(listing_status_filter(s, marketplace, day) for s in listing_status)))
    if asset_type is not None:
        query = query.where(Listing.asset_type == asset_type)
    if token is not None:
        query = query.where(Listing.token_id == token)
    if seller is not None:
        query = query.where(Listing.seller == normalize_address(seller))
    if (after := page.after_id()) is not None:
        query = query.where(Listing.listing_id > after)
    rows = db.scalars(query.order_by(Listing.listing_id).limit(page.fetch)).all()
    listings = page.take(rows, lambda x: str(x.listing_id))
    return listings_out(db, listings, marketplace, day)


@router.get("/listings/{listing_id}")
def get_listing(listing_id: IdPath, db: Db, deployment: DeploymentDep) -> schemas.ListingOut:
    listing = db.get(Listing, listing_id)
    if listing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "listing not found")
    return listing_out(db, listing, deployment.addresses["CitrusMarketplace"].lower(), today(db))


@router.get("/trades")
def list_trades(db: Db, page: PageDep, listing: int | None = None) -> list[schemas.TradeOut]:
    """Chain order; the cursor is `block-logIndex` of the last trade."""
    query = select(Trade)
    if listing is not None:
        query = query.where(Trade.listing_id == listing)
    if (after := page.after_event()) is not None:
        query = query.where(tuple_(Trade.block_number, Trade.log_index) > after)
    rows = db.scalars(query.order_by(Trade.block_number, Trade.log_index).limit(page.fetch)).all()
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
        for t in page.take(rows, lambda t: f"{t.block_number}-{t.log_index}")
    ]
