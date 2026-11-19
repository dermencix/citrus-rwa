from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, Lot, LotBalance
from citrus.indexer.handlers import ZERO_ADDRESS, find, get_or_create, on
from citrus.indexer.handlers.trees import _set_operator


@on("CitrusHarvestToken", "LotCreated")
def lot_created(s: Session, e: ChainEvent) -> None:
    spec = e.args["spec"]
    s.add(
        Lot(
            lot_id=int(e.args["lotId"]),
            lot_key=e.args["lotKey"],
            crop_id=int(spec["cropId"]),
            grade=int(spec["grade"]),
            location_id=int(spec["locationId"]),
            harvest_week=int(spec["harvestWeek"]),
            storage_class=int(spec["storageClass"]),
            expiry_day=int(spec["expiryDay"]),
            total_supply=0,
            approved_grams=0,
            claimed_grams=0,
            burned_grams=0,
            consumed_grams=0,
        )
    )


def require_lot(s: Session, lot_id: int) -> Lot:
    lot = find(s, Lot, lot_id)
    if lot is None:
        raise LookupError(f"lot {lot_id} not projected yet")
    return lot


def _move(s: Session, sender: str, receiver: str, lot_id: int, grams: int) -> None:
    # ERC-1155 allows zero-value transfers, mints and burns, even of ids that were never created
    # (CitrusHarvestToken lets anyone burn 0 of any id). They change no balance or supply, so they
    # stay in chain_events only. A positive amount on an unknown lot is still an error.
    if grams == 0:
        return
    if sender == ZERO_ADDRESS:
        require_lot(s, lot_id).total_supply += grams
    else:
        get_or_create(s, LotBalance, {"balance": 0}, lot_id=lot_id, account=sender).balance -= grams
    if receiver == ZERO_ADDRESS:
        lot = require_lot(s, lot_id)
        lot.total_supply -= grams
        lot.burned_grams += grams
    else:
        get_or_create(s, LotBalance, {"balance": 0}, lot_id=lot_id, account=receiver).balance += grams


@on("CitrusHarvestToken", "TransferSingle")
def transfer_single(s: Session, e: ChainEvent) -> None:
    _move(s, e.args["from"], e.args["to"], int(e.args["id"]), int(e.args["value"]))


@on("CitrusHarvestToken", "TransferBatch")
def transfer_batch(s: Session, e: ChainEvent) -> None:
    for lot_id, value in zip(e.args["ids"], e.args["values"], strict=True):
        _move(s, e.args["from"], e.args["to"], int(lot_id), int(value))


@on("CitrusHarvestToken", "ApprovalForAll")
def approval_for_all(s: Session, e: ChainEvent) -> None:
    _set_operator(s, "harvest", e)
