"""SIM allowance projection (M7.4): Approval sets it; the marketplace's and the exchange's own events
spend it (OZ v5 emits no Approval in transferFrom); an unlimited allowance is never lowered."""

from collections.abc import Mapping
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, SimAllowance
from citrus.indexer.handlers.market import listed, purchased
from citrus.indexer.handlers.sim import approval
from citrus.indexer.handlers.spot import settled

BUYER = "0x" + "aa" * 20
SELLER = "0x" + "bb" * 20
MARKET = "0x" + "3a" * 20
SPOT = "0x" + "5e" * 20
PRICE = 25 * 10**15


def _ev(contract: str, name: str, args: Mapping[str, object], address: str, log_index: int = 0) -> ChainEvent:
    return ChainEvent(
        contract=contract,
        event_name=name,
        args=dict(args),
        address=address,
        block_number=1,
        log_index=log_index,
        tx_hash="0x" + "ff" * 32,
    )


def _approve(db: Session, spender: str, value: int) -> None:
    approval(
        db, _ev("MockSIM", "Approval", {"owner": BUYER, "spender": spender, "value": str(value)}, "0x00")
    )


def _allowance(db: Session, spender: str) -> int:
    db.flush()
    row = db.get(SimAllowance, (BUYER, spender))
    assert row is not None
    return int(row.amount)


def _settled(maker_side: int, grams: int, log_index: int) -> ChainEvent:
    args = {
        "makerHash": "0x" + "01" * 32,
        "takerHash": "0x" + "02" * 32,
        "lotId": "1",
        "buyer": BUYER,
        "seller": SELLER,
        "makerSide": str(maker_side),
        "amount": str(grams),
        "pricePerGram": str(PRICE),
        "fee": str(PRICE * grams // 100),
    }
    return _ev("CitrusSpotSettlement", "Settled", args, SPOT, log_index)


def test_spot_spends_the_value_plus_the_fee_only_when_the_buyer_takes(db: Session) -> None:
    _approve(db, SPOT, 1_000 * 10**18)
    settled(db, _settled(1, 1_000, 1))  # maker sells: the buyer is the taker and pays the fee
    assert _allowance(db, SPOT) == 1_000 * 10**18 - PRICE * 1_000 * 101 // 100
    settled(db, _settled(0, 1_000, 2))  # maker buys: no fee for the buyer
    assert _allowance(db, SPOT) == 1_000 * 10**18 - PRICE * 1_000 * 101 // 100 - PRICE * 1_000


def test_marketplace_spends_the_total(db: Session) -> None:
    _approve(db, MARKET, 100 * 10**18)
    listed(
        db,
        _ev(
            "CitrusMarketplace",
            "Listed",
            {
                "listingId": "1",
                "seller": SELLER,
                "assetType": "1",
                "tokenId": "1",
                "amount": "5000",
                "pricePerUnit": str(PRICE),
                "validUntilDay": str(2**32 - 1),
                "epoch": "0",
                "treeTransfers": "0",
            },
            MARKET,
        ),
    )
    purchased(
        db,
        _ev(
            "CitrusMarketplace",
            "Purchased",
            {
                "listingId": "1",
                "buyer": BUYER,
                "seller": SELLER,
                "amount": "1000",
                "totalPrice": str(PRICE * 1000),
                "fee": str(PRICE * 10),
            },
            MARKET,
            1,
        ),
    )
    assert _allowance(db, MARKET) == 100 * 10**18 - PRICE * 1000


def test_unlimited_is_never_lowered_and_approval_overwrites(db: Session) -> None:
    _approve(db, SPOT, 2**256 - 1)
    settled(db, _settled(1, 1_000, 1))
    assert _allowance(db, SPOT) == 2**256 - 1
    _approve(db, SPOT, 7)
    assert _allowance(db, SPOT) == 7
    assert db.get(SimAllowance, (BUYER, SPOT)).amount == Decimal(7)  # type: ignore[union-attr]


def test_a_spend_without_an_allowance_stops_the_projection(db: Session) -> None:
    with pytest.raises(LookupError):
        settled(db, _settled(1, 1_000, 1))
