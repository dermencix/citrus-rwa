"""Model -> response conversions shared by routers."""

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select
from sqlalchemy.orm import Session

from citrus.api import schemas
from citrus.db.models import (
    CropFreeze,
    Listing,
    Lot,
    LotBalance,
    OperatorApproval,
    Season,
    SellerEpoch,
    TreeOwnership,
    TreeSeason,
)
from citrus.db.models.projections import NO_EXPIRY
from citrus.domain.lots import lot_status
from citrus.metadata.documents import tree_label as tree_label  # re-exported for routers

ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


def wei(value: Decimal | int) -> str:
    """Decimal string without exponent notation (Decimal('1.2E+21') would break clients)."""
    return str(int(value))


def normalize_address(value: str) -> str:
    if not ADDRESS_RE.match(value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid address")
    return value.lower()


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
        fee_wei=wei(ts.fee_wei),
        fee_due_wei=wei(fee_due_wei(ts)),
        fee_paid=ts.fee_payer is not None,
        fee_payer=ts.fee_payer,
        forfeited_grams=ts.forfeited_grams,
    )


def fee_due_wei(ts: TreeSeason) -> int:
    """CitrusSeasonManager.feeDue: the fee until it is paid, independent of the clock."""
    return 0 if ts.fee_payer is not None else int(ts.fee_wei)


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


SNAPSHOT_TAKEN = ("Snapshotting", "Locked", "Harvesting")  # season right fixed, season not over


class ListingView:
    """Everything the listing checks read, loaded for a whole page of listings in a fixed number
    of queries (was up to eight per listing)."""

    def __init__(self, s: Session, listings: Sequence[Listing], marketplace: str, today: int):
        self.marketplace, self.today = marketplace, today
        sellers = {x.seller for x in listings}
        tree_ids = {x.token_id for x in listings if x.asset_type == "Tree"}
        lot_ids = {x.token_id for x in listings if x.asset_type != "Tree"}
        self.epochs = {
            e.seller: e.epoch for e in s.scalars(select(SellerEpoch).where(SellerEpoch.seller.in_(sellers)))
        }
        self.trees = {
            t.tree_id: t for t in s.scalars(select(TreeOwnership).where(TreeOwnership.tree_id.in_(tree_ids)))
        }
        self.approvals = {
            (a.token, a.owner)
            for a in s.scalars(
                select(OperatorApproval).where(
                    OperatorApproval.owner.in_(sellers),
                    OperatorApproval.operator == marketplace,
                    OperatorApproval.approved,
                )
            )
        }
        self.lots = {lot.lot_id: lot for lot in s.scalars(select(Lot).where(Lot.lot_id.in_(lot_ids)))}
        self.balances = {
            (b.lot_id, b.account): b.balance
            for b in s.scalars(
                select(LotBalance).where(LotBalance.lot_id.in_(lot_ids), LotBalance.account.in_(sellers))
            )
        }
        self.freezes: dict[int, CropFreeze] = {}
        self.seasons: dict[int, list[Season]] = {}
        if tree_ids:
            self.freezes = {f.crop_id: f for f in s.scalars(select(CropFreeze))}
            for season in s.scalars(select(Season).order_by(Season.marketing_year)):
                self.seasons.setdefault(season.crop_id, []).append(season)

    def alive(self, listing: Listing) -> bool:
        """ADR-0010: not past its last day, the seller's epoch unchanged and, for a tree, not moved
        since. Unlike a stale listing (no balance or approval), a dead one can never be bought again."""
        if self.today > listing.valid_until_day:
            return False
        if self.epochs.get(listing.seller, 0) != listing.epoch:
            return False
        if listing.asset_type == "Tree":
            tree = self.trees.get(listing.token_id)
            return tree is not None and tree.transfer_count == listing.tree_transfers
        return True

    def fillable_amount(self, listing: Listing) -> int:
        """How much of the listing a buyer could take right now. Mirrors the marketplace's
        stale-listing checks plus the lot's lazy expiry; computed on read instead of stored."""
        if not listing.active or not self.alive(listing):
            return 0
        if listing.asset_type == "Tree":
            tree = self.trees.get(listing.token_id)
            if tree is None or tree.owner != listing.seller:
                return 0
            approved = tree.approved == self.marketplace or ("tree", listing.seller) in self.approvals
            return 1 if approved else 0
        lot = self.lots.get(listing.token_id)
        if lot is None or lot_status(self.today, lot.expiry_day, lot.total_supply) != "Active":
            return 0
        if ("harvest", listing.seller) not in self.approvals:
            return 0
        return min(listing.remaining, self.balances.get((listing.token_id, listing.seller), 0))

    def rights(self, listing: Listing) -> schemas.ListingRightsOut | None:
        """Season rights a tree buyer would get right now; None for lots or unknown trees."""
        if listing.asset_type != "Tree":
            return None
        tree = self.trees.get(listing.token_id)
        if tree is None:
            return None
        freeze = self.freezes.get(tree.crop_id)
        seasons = self.seasons.get(tree.crop_id, [])
        return schemas.ListingRightsOut(
            snapshot_count=freeze.snapshot_count if freeze else 0,
            included=[season_label(x.marketing_year) for x in seasons if x.state == "Open"],
            kept_by_seller=[season_label(x.marketing_year) for x in seasons if x.state in SNAPSHOT_TAKEN],
            frozen=bool(freeze and freeze.frozen),
        )

    def out(self, listing: Listing) -> schemas.ListingOut:
        alive = listing.active and self.alive(listing)
        fillable = self.fillable_amount(listing)
        return schemas.ListingOut(
            listing_id=listing.listing_id,
            seller=listing.seller,
            asset_type=listing.asset_type,
            token_id=listing.token_id,
            remaining=listing.remaining,
            price_per_unit=wei(listing.price_per_unit),
            active=listing.active,
            alive=alive,
            status=listing_status(listing, alive, fillable),
            valid_until_day=None if listing.valid_until_day == NO_EXPIRY else listing.valid_until_day,
            fillable_amount=fillable,
            rights=self.rights(listing),
        )


ListingStatus = Literal["buyable", "stale", "dead", "closed"]
SeasonState = Literal["Open", "Snapshotting", "Locked", "Harvesting", "Finalized"]


def listing_status(listing: Listing, alive: bool, fillable: int) -> ListingStatus:
    """closed: filled or cancelled on chain. dead: still active on chain but can never be bought
    again (expired, epoch-cancelled, tree moved; ADR-0010). stale: alive, but not buyable right now
    (seller lacks the token or the approval, lot expired). buyable: a purchase would go through."""
    if not listing.active:
        return "closed"
    if not alive:
        return "dead"
    return "buyable" if fillable > 0 else "stale"


def _approved_for_all(token: str, marketplace: str) -> ColumnElement[bool]:
    return exists().where(
        OperatorApproval.token == token,
        OperatorApproval.owner == Listing.seller,
        OperatorApproval.operator == marketplace,
        OperatorApproval.approved,
    )


def listing_status_filter(status: ListingStatus, marketplace: str, today: int) -> ColumnElement[bool]:
    """The same classification as `ListingView` (alive, fillable_amount, listing_status) as SQL, so a
    status filter pages with a stable keyset instead of filtering a page after the fact.
    `tests/api/test_list_filters.py` checks that both agree on every combination of states."""
    epoch = select(SellerEpoch.epoch).where(SellerEpoch.seller == Listing.seller).scalar_subquery()
    tree_unmoved = exists().where(
        TreeOwnership.tree_id == Listing.token_id, TreeOwnership.transfer_count == Listing.tree_transfers
    )
    alive = and_(
        Listing.active,
        Listing.valid_until_day >= today,
        func.coalesce(epoch, 0) == Listing.epoch,
        or_(Listing.asset_type != "Tree", tree_unmoved),
    )
    tree_fillable = and_(
        Listing.asset_type == "Tree",
        exists().where(
            TreeOwnership.tree_id == Listing.token_id,
            TreeOwnership.owner == Listing.seller,
            or_(TreeOwnership.approved == marketplace, _approved_for_all("tree", marketplace)),
        ),
    )
    lot_fillable = and_(
        Listing.asset_type != "Tree",
        Listing.remaining > 0,
        exists().where(Lot.lot_id == Listing.token_id, Lot.expiry_day >= today),
        _approved_for_all("harvest", marketplace),
        exists().where(
            LotBalance.lot_id == Listing.token_id,
            LotBalance.account == Listing.seller,
            LotBalance.balance > 0,
        ),
    )
    buyable = and_(alive, or_(tree_fillable, lot_fillable))
    match status:
        case "closed":
            return not_(Listing.active)
        case "dead":
            return and_(Listing.active, not_(alive))
        case "stale":
            return and_(alive, not_(buyable))
        case "buyable":
            return buyable


def listings_out(
    s: Session, listings: Sequence[Listing], marketplace: str, today: int
) -> list[schemas.ListingOut]:
    view = ListingView(s, listings, marketplace, today)
    return [view.out(x) for x in listings]


def listing_out(s: Session, listing: Listing, marketplace: str, today: int) -> schemas.ListingOut:
    return listings_out(s, [listing], marketplace, today)[0]
