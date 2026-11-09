"""Harvest token handler: zero-value moves are no-ops, a positive amount on an unknown lot is an error."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, LotBalance
from citrus.indexer.handlers import ZERO_ADDRESS
from citrus.indexer.handlers.harvest import transfer_batch, transfer_single

USER = "0x" + "aa" * 20
OTHER = "0x" + "bb" * 20


def _event(name: str, args: dict[str, object]) -> ChainEvent:
    return ChainEvent(contract="CitrusHarvestToken", event_name=name, args=args)


def _single(sender: str, receiver: str, lot_id: int, value: int) -> ChainEvent:
    return _event(
        "TransferSingle",
        {"operator": USER, "from": sender, "to": receiver, "id": str(lot_id), "value": str(value)},
    )


def test_zero_value_moves_of_unknown_lots_change_nothing(db: Session) -> None:
    transfer_single(db, _single(USER, ZERO_ADDRESS, 999, 0))  # burn(user, 999, 0)
    transfer_single(db, _single(USER, OTHER, 999, 0))
    transfer_single(db, _single(ZERO_ADDRESS, USER, 999, 0))
    transfer_batch(
        db,
        _event(
            "TransferBatch",
            {"operator": USER, "from": USER, "to": ZERO_ADDRESS, "ids": ["998", "999"], "values": ["0", "0"]},
        ),
    )
    db.flush()
    assert db.scalars(select(LotBalance)).all() == []


def test_positive_amount_on_an_unknown_lot_is_still_an_error(db: Session) -> None:
    with pytest.raises(LookupError, match="lot 999 not projected yet"):
        transfer_single(db, _single(USER, ZERO_ADDRESS, 999, 1))
    with pytest.raises(LookupError):
        transfer_single(db, _single(ZERO_ADDRESS, USER, 999, 5))
