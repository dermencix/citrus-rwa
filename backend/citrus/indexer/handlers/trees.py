from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, CropFreeze, OperatorApproval, TreeOwnership
from citrus.indexer.handlers import ZERO_ADDRESS, find, get_or_create, on, remove


@on("CitrusTreeNFT", "TreeMinted")
def tree_minted(s: Session, e: ChainEvent) -> None:
    # Emitted before the ERC-721 Transfer of the same mint.
    row = get_or_create(
        s,
        TreeOwnership,
        {"owner": e.args["to"], "crop_id": 0, "updated_block": e.block_number},
        tree_id=int(e.args["treeId"]),
    )
    row.crop_id = int(e.args["cropId"])


@on("CitrusTreeNFT", "Transfer")
def transfer(s: Session, e: ChainEvent) -> None:
    tree_id = int(e.args["tokenId"])
    row = get_or_create(
        s,
        TreeOwnership,
        {"owner": e.args["to"], "crop_id": 0, "updated_block": e.block_number},
        tree_id=tree_id,
    )
    if e.args["to"] == ZERO_ADDRESS:
        remove(s, row)
        return
    if e.args["from"] != ZERO_ADDRESS:
        row.transfer_count += 1  # mirrors CitrusTreeNFT.transferCount (mints do not count)
    row.owner = e.args["to"]
    row.approved = None  # ERC-721 clears the single-token approval on transfer
    row.updated_block = e.block_number


@on("CitrusTreeNFT", "Approval")
def approval(s: Session, e: ChainEvent) -> None:
    row = find(s, TreeOwnership, int(e.args["tokenId"]))
    if row is not None:
        approved = e.args["approved"]
        row.approved = None if approved == ZERO_ADDRESS else approved


@on("CitrusTreeNFT", "ApprovalForAll")
def approval_for_all(s: Session, e: ChainEvent) -> None:
    _set_operator(s, "tree", e)


@on("CitrusTreeNFT", "CropFrozenSet")
def crop_frozen(s: Session, e: ChainEvent) -> None:
    row = get_or_create(s, CropFreeze, {"frozen": False, "snapshot_count": 0}, crop_id=int(e.args["cropId"]))
    row.frozen = bool(e.args["frozen"])
    if row.frozen:
        row.snapshot_count += 1  # mirrors CitrusTreeNFT.snapshotCount


def _set_operator(s: Session, token: str, e: ChainEvent) -> None:
    # ERC-721 names the holder `owner`, ERC-1155 names it `account`.
    owner = e.args.get("owner") or e.args["account"]
    get_or_create(
        s, OperatorApproval, {"approved": False}, token=token, owner=owner, operator=e.args["operator"]
    ).approved = bool(e.args["approved"])
