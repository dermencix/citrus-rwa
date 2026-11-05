"""Model -> response conversions shared by routers."""

import re
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from citrus.api import schemas
from citrus.db.models import Listing, Lot, LotBalance, OperatorApproval, TreeOwnership, TreeSeason
from citrus.domain.lots import lot_status

ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


def wei(value: Decimal | int) -> str:
    """Decimal string without exponent notation (Decimal('1.2E+21') would break clients)."""
    return str(int(value))


def normalize_address(value: str) -> str:
    if not ADDRESS_RE.match(value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid address")
    return value.lower()


def tree_label(tree_id: int) -> str:
    return f"TREE-{tree_id:04d}"


def season_label(marketing_year: int) -> str:
    return f"{marketing_year}/{(marketing_year + 1) % 100:02d}"


def tree_season_out(ts: TreeSeason) -> schemas.TreeSeasonOut:
    return schemas.TreeSeasonOut(
        season_id=ts.season_id,
        tree_id=ts.tree_id,
        beneficiary=ts.beneficiary,
        planned=ts.planned,
        harvest_day=ts.harvest_day,
        latest_report_id=ts.latest_report_id,
    )


def lot_out(lot: Lot, today: int) -> schemas.LotOut:
    return schemas.LotOut(
        lot_id=lot.lot_id,
        lot_key=lot.lot_key,
        crop_id=lot.crop_id,
        grade=lot.grade,
        location_id=lot.location_id,
        harvest_week=lot.harvest_week,
        storage_class=lot.storage_class,
        expiry_day=lot.expiry_day,
        status=lot_status(today, lot.expiry_day, lot.total_supply),
        total_supply=lot.total_supply,
        approved_grams=lot.approved_grams,
        claimed_grams=lot.claimed_grams,
    )


def _operator_approved(s: Session, token: str, owner: str, operator: str) -> bool:
    row = s.get(OperatorApproval, {"token": token, "owner": owner, "operator": operator})
    return bool(row and row.approved)


def fillable_amount(s: Session, listing: Listing, marketplace: str, today: int) -> int:
    """How much of the listing a buyer could take right now. Mirrors the marketplace's stale-listing
    checks plus the lot's lazy expiry; computed on read instead of stored."""
    if not listing.active:
        return 0
    if listing.asset_type == "Tree":
        tree = s.get(TreeOwnership, listing.token_id)
        if tree is None or tree.owner != listing.seller:
            return 0
        approved = tree.approved == marketplace or _operator_approved(s, "tree", listing.seller, marketplace)
        return 1 if approved else 0
    lot = s.get(Lot, listing.token_id)
    if lot is None or lot_status(today, lot.expiry_day, lot.total_supply) != "Active":
        return 0
    if not _operator_approved(s, "harvest", listing.seller, marketplace):
        return 0
    balance = s.get(LotBalance, {"lot_id": listing.token_id, "account": listing.seller})
    return min(listing.remaining, balance.balance if balance else 0)


def listing_out(s: Session, listing: Listing, marketplace: str, today: int) -> schemas.ListingOut:
    return schemas.ListingOut(
        listing_id=listing.listing_id,
        seller=listing.seller,
        asset_type=listing.asset_type,
        token_id=listing.token_id,
        remaining=listing.remaining,
        price_per_unit=wei(listing.price_per_unit),
        active=listing.active,
        fillable_amount=fillable_amount(s, listing, marketplace, today),
    )
