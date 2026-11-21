"""Spot settlement handlers (M7.2): order states from fills and cancels, epochs, failed fills."""

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from web3 import Web3

from citrus.db.models import ChainEvent, SpotEpoch, SpotFailedFill, SpotOrderState, SpotSettlement
from citrus.indexer.handlers.sim import approval
from citrus.indexer.handlers.spot import (
    epoch_incremented,
    error_name,
    fill_failed,
    order_cancelled,
    settled,
)

BUYER = "0x" + "aa" * 20
SELLER = "0x" + "bb" * 20
H1 = "0x" + "01" * 32
H2 = "0x" + "02" * 32
H3 = "0x" + "03" * 32
SPOT = "0x" + "5e" * 20
PRICE = 25 * 10**15


def _event(name: str, args: dict[str, object], log_index: int = 0) -> ChainEvent:
    return ChainEvent(
        contract="CitrusSpotSettlement",
        event_name=name,
        args=args,
        block_number=10,
        log_index=log_index,
        tx_hash="0x" + "ff" * 32,
        address=SPOT,
    )


@pytest.fixture(autouse=True)
def _unlimited_allowance(db: Session) -> None:
    """Settled spends the buyer's SIM allowance for the exchange (test_sim_allowances.py)."""
    approval(
        db,
        ChainEvent(
            contract="MockSIM",
            event_name="Approval",
            args={"owner": BUYER, "spender": SPOT, "value": str(2**256 - 1)},
        ),
    )


def _settled(maker: str, taker: str, maker_side: int, amount: int, log_index: int) -> ChainEvent:
    return _event(
        "Settled",
        {
            "makerHash": maker,
            "takerHash": taker,
            "lotId": "1",
            "buyer": BUYER,
            "seller": SELLER,
            "makerSide": str(maker_side),
            "amount": str(amount),
            "pricePerGram": str(PRICE),
            "fee": str(PRICE * amount // 100),
        },
        log_index,
    )


def _selector(signature: str) -> str:
    return "0x" + Web3.keccak(text=signature)[:4].hex().removeprefix("0x")


def test_fills_accumulate_per_order_and_name_each_side(db: Session) -> None:
    settled(db, _settled(H1, H2, 1, 1_000, 0))  # maker sells
    settled(db, _settled(H1, H3, 1, 500, 1))  # the same ask fills again
    settled(db, _settled(H3, H1, 0, 250, 2))  # H3 (the buyer) is now the maker
    db.flush()
    states = {r.order_hash: r for r in db.scalars(select(SpotOrderState))}
    assert states[H1].filled == 1_750
    assert states[H1].trader == SELLER
    assert states[H2].trader == BUYER and states[H2].filled == 1_000
    assert states[H3].trader == BUYER and states[H3].filled == 750
    rows = db.scalars(select(SpotSettlement).order_by(SpotSettlement.log_index)).all()
    assert [r.amount for r in rows] == [1_000, 500, 250]
    assert rows[0].price_per_gram == Decimal(PRICE) and rows[0].fee == Decimal(PRICE * 10)


def test_cancel_marks_an_order_never_seen_filled(db: Session) -> None:
    order_cancelled(db, _event("OrderCancelled", {"orderHash": H1, "trader": SELLER}))
    settled(db, _settled(H2, H3, 0, 1_000, 1))
    order_cancelled(db, _event("OrderCancelled", {"orderHash": H2, "trader": BUYER}, 2))
    db.flush()
    states = {r.order_hash: r for r in db.scalars(select(SpotOrderState))}
    assert states[H1].cancelled and states[H1].filled == 0 and states[H1].trader == SELLER
    assert states[H2].cancelled and states[H2].filled == 1_000


def test_epochs(db: Session) -> None:
    epoch_incremented(db, _event("EpochIncremented", {"trader": BUYER, "epoch": "1"}))
    epoch_incremented(db, _event("EpochIncremented", {"trader": BUYER, "epoch": "2"}, 1))
    db.flush()
    assert [(r.trader, r.epoch) for r in db.scalars(select(SpotEpoch))] == [(BUYER, 2)]


def test_failed_fill_keeps_the_reason_and_names_the_error(db: Session) -> None:
    reason = _selector("InvalidSignature(bytes32)") + "11" * 32
    fill_failed(db, _event("FillFailed", {"makerHash": H1, "takerHash": H2, "lotId": "1", "reason": reason}))
    db.flush()
    row = db.scalars(select(SpotFailedFill)).one()
    assert row.reason == reason
    assert row.error_name == "InvalidSignature"
    assert db.scalars(select(SpotOrderState)).all() == [], "a failed fill changes no order"


def test_error_names() -> None:
    assert error_name(_selector("ERC1155InvalidReceiver(address)") + "00" * 32) == "ERC1155InvalidReceiver"
    assert error_name(_selector("ReentrancyGuardReentrantCall()")) == "ReentrancyGuardReentrantCall"
    assert error_name("0x08c379a0" + "00" * 64) == "Error"
    assert error_name("0x") is None
    assert error_name("0xdeadbeef") is None
