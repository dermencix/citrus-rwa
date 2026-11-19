"""Handler lookups do not flush: rows added in the same flush cycle must still be found, a row created
and removed before any flush must leave nothing behind, and new rows carry their column defaults."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, Listing, RoleAssignment, SimBalance, TreeOwnership
from citrus.indexer.handlers import ZERO_ADDRESS, find, get_or_create
from citrus.indexer.handlers.market import cancelled, listed
from citrus.indexer.handlers.roles import _granted, _revoked  # pyright: ignore[reportPrivateUsage]
from citrus.indexer.handlers.trees import transfer, tree_minted

USER = "0x" + "aa" * 20
ROLE = "0x" + "11" * 32


def _event(contract: str, name: str, **args: object) -> ChainEvent:
    return ChainEvent(contract=contract, event_name=name, block_number=1, args=args)


def test_rows_added_in_this_flush_cycle_are_found(db: Session) -> None:
    listed(
        db,
        _event(
            "CitrusMarketplace",
            "Listed",
            listingId="7",
            seller=USER,
            assetType="1",
            tokenId="3",
            amount="1000",
            pricePerUnit="5",
            validUntilDay="10",
            epoch="0",
            treeTransfers="0",
        ),
    )
    assert db.new  # not flushed: the listing is only pending
    cancelled(db, _event("CitrusMarketplace", "Cancelled", listingId="7"))
    db.flush()
    listing = db.get(Listing, 7)
    assert listing is not None and not listing.active


def test_get_or_create_returns_the_pending_row_and_fills_defaults(db: Session) -> None:
    first = get_or_create(db, SimBalance, account=USER)
    assert first.balance == 0  # the column default, before any INSERT
    first.balance += 5
    assert get_or_create(db, SimBalance, account=USER) is first
    assert find(db, SimBalance, USER) is first
    db.flush()
    assert db.scalar(select(SimBalance.balance).where(SimBalance.account == USER)) == 5


def test_a_row_created_and_removed_before_a_flush_leaves_nothing(db: Session) -> None:
    tree_minted(db, _event("CitrusTreeNFT", "TreeMinted", treeId="9", cropId="1", to=USER))
    transfer(db, _event("CitrusTreeNFT", "Transfer", **{"from": ZERO_ADDRESS, "to": USER, "tokenId": "9"}))
    transfer(db, _event("CitrusTreeNFT", "Transfer", **{"from": USER, "to": ZERO_ADDRESS, "tokenId": "9"}))
    _granted(db, _event("SimClock", "RoleGranted", role=ROLE, account=USER, sender=USER))
    _revoked(db, _event("SimClock", "RoleRevoked", role=ROLE, account=USER, sender=USER))
    db.flush()
    assert db.scalars(select(TreeOwnership)).all() == []
    assert db.scalars(select(RoleAssignment)).all() == []
