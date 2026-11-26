"""CitrusSpotSettlement (M7.2, ADR-0009): settled and failed fills, cancellations and epochs.

A fill's two orders are known on chain only by their EIP-712 hash; the trader of each side follows
from the event (the maker is the buyer when `makerSide` is 0, the seller otherwise).
"""

import json
from decimal import Decimal
from functools import cache

from sqlalchemy.orm import Session
from web3 import Web3

from citrus.chain.registry import ABI_DIR, CONTRACT_NAMES
from citrus.db.models import ChainEvent, SpotEpoch, SpotFailedFill, SpotFee, SpotOrderState, SpotSettlement
from citrus.indexer.handlers import get_or_create, on
from citrus.indexer.handlers.sim import spend_allowance

C = "CitrusSpotSettlement"
BUY = 0


@cache
def error_names() -> dict[str, str]:
    """Revert selector (0x-hex) -> error name, from the committed ABIs of every contract (a fill can
    fail in the settlement, the SIM token or the harvest token) plus Solidity's built-in errors."""
    names = {"0x08c379a0": "Error", "0x4e487b71": "Panic"}
    for contract in CONTRACT_NAMES:
        abi = json.loads((ABI_DIR / f"{contract}.json").read_text(encoding="utf-8"))
        for item in abi:
            if item.get("type") == "error":
                signature = f"{item['name']}({','.join(i['type'] for i in item.get('inputs', []))})"
                selector = "0x" + Web3.keccak(text=signature)[:4].hex().removeprefix("0x")
                names.setdefault(selector, item["name"])
    return names


def error_name(reason: str) -> str | None:
    return error_names().get(reason[:10].lower()) if len(reason) >= 10 else None


def _order(s: Session, order_hash: str, trader: str) -> SpotOrderState:
    return get_or_create(s, SpotOrderState, {"trader": trader}, order_hash=order_hash)


@on(C, "Settled")
def settled(s: Session, e: ChainEvent) -> None:
    a = e.args
    amount = int(a["amount"])
    maker_side = int(a["makerSide"])
    buyer, seller = a["buyer"], a["seller"]
    maker, taker = (buyer, seller) if maker_side == BUY else (seller, buyer)
    s.add(
        SpotSettlement(
            block_number=e.block_number,
            log_index=e.log_index,
            tx_hash=e.tx_hash,
            maker_hash=a["makerHash"],
            taker_hash=a["takerHash"],
            lot_id=int(a["lotId"]),
            buyer=buyer,
            seller=seller,
            maker_side=maker_side,
            amount=amount,
            price_per_gram=Decimal(a["pricePerGram"]),
            fee=Decimal(a["fee"]),
        )
    )
    _order(s, a["makerHash"], maker).filled += amount
    _order(s, a["takerHash"], taker).filled += amount
    # The buyer paid through the exchange: the trade value, plus the fee when the buyer is the taker.
    total = int(a["pricePerGram"]) * amount
    spend_allowance(s, buyer, e.address, total + (int(a["fee"]) if maker_side != BUY else 0))


@on(C, "FillFailed")
def fill_failed(s: Session, e: ChainEvent) -> None:
    a = e.args
    s.add(
        SpotFailedFill(
            block_number=e.block_number,
            log_index=e.log_index,
            tx_hash=e.tx_hash,
            maker_hash=a["makerHash"],
            taker_hash=a["takerHash"],
            lot_id=int(a["lotId"]),
            reason=a["reason"],
            error_name=error_name(a["reason"]),
        )
    )


@on(C, "OrderCancelled")
def order_cancelled(s: Session, e: ChainEvent) -> None:
    _order(s, e.args["orderHash"], e.args["trader"]).cancelled = True


@on(C, "EpochIncremented")
def epoch_incremented(s: Session, e: ChainEvent) -> None:
    get_or_create(s, SpotEpoch, {"epoch": 0}, trader=e.args["trader"]).epoch = int(e.args["epoch"])


@on(C, "FeeSet")
def fee_set(s: Session, e: ChainEvent) -> None:
    """The taker fee in force (the constructor emits the starting one)."""
    get_or_create(s, SpotFee, {"fee_bps": 0}, id=1).fee_bps = int(e.args["feeBps"])
