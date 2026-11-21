from decimal import Decimal

from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, Listing, SellerEpoch, Trade
from citrus.indexer.handlers import find, get_or_create, on
from citrus.indexer.handlers.sim import spend_allowance

C = "CitrusMarketplace"
ASSET_TYPES = ["Tree", "Harvest"]


def _listing(s: Session, e: ChainEvent) -> Listing:
    listing = find(s, Listing, int(e.args["listingId"]))
    if listing is None:
        raise LookupError(f"listing {e.args['listingId']} not projected yet")
    return listing


@on(C, "Listed")
def listed(s: Session, e: ChainEvent) -> None:
    s.add(
        Listing(
            listing_id=int(e.args["listingId"]),
            seller=e.args["seller"],
            asset_type=ASSET_TYPES[int(e.args["assetType"])],
            token_id=int(e.args["tokenId"]),
            remaining=int(e.args["amount"]),
            price_per_unit=Decimal(e.args["pricePerUnit"]),
            active=True,
            created_block=e.block_number,
            valid_until_day=int(e.args["validUntilDay"]),
            epoch=int(e.args["epoch"]),
            tree_transfers=int(e.args["treeTransfers"]),
        )
    )


@on(C, "SellerEpochIncremented")
def seller_epoch_incremented(s: Session, e: ChainEvent) -> None:
    get_or_create(s, SellerEpoch, {"epoch": 0}, seller=e.args["seller"]).epoch = int(e.args["epoch"])


@on(C, "PriceUpdated")
def price_updated(s: Session, e: ChainEvent) -> None:
    _listing(s, e).price_per_unit = Decimal(e.args["pricePerUnit"])


@on(C, "Cancelled")
def cancelled(s: Session, e: ChainEvent) -> None:
    _listing(s, e).active = False


@on(C, "Purchased")
def purchased(s: Session, e: ChainEvent) -> None:
    listing = _listing(s, e)
    amount = int(e.args["amount"])
    listing.remaining -= amount
    if listing.remaining == 0:
        listing.active = False
    s.add(
        Trade(
            block_number=e.block_number,
            log_index=e.log_index,
            tx_hash=e.tx_hash,
            listing_id=listing.listing_id,
            buyer=e.args["buyer"],
            seller=e.args["seller"],
            amount=amount,
            total_price=Decimal(e.args["totalPrice"]),
            fee=Decimal(e.args["fee"]),
        )
    )
    # The buyer paid the total through the marketplace: two transferFroms from its allowance.
    spend_allowance(s, e.args["buyer"], e.address, int(e.args["totalPrice"]))
