"""The shared EIP-712 spot order vector (contracts/test/vectors/spot_order.json) in Python."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data

from citrus.exchange.order import Order, order_hash, type_hash, typed_data

VECTOR = Path(__file__).resolve().parents[3] / "contracts" / "test" / "vectors" / "spot_order.json"


@pytest.fixture(scope="module")
def vector() -> dict[str, Any]:
    return json.loads(VECTOR.read_text(encoding="utf-8"))


def _order(v: dict[str, Any]) -> Order:
    o = v["order"]
    return Order(
        trader=o["trader"],
        side=int(o["side"]),
        lot_id=int(o["lotId"]),
        amount=int(o["amount"]),
        price_per_gram=int(o["pricePerGram"]),
        valid_until_day=int(o["validUntilDay"]),
        epoch=int(o["epoch"]),
        salt=int(o["salt"]),
        post_only=bool(o["postOnly"]),
    )


def test_type_hash(vector: dict[str, Any]) -> None:
    assert "0x" + type_hash().hex() == vector["typeHash"]


def test_domain_struct_and_digest(vector: dict[str, Any]) -> None:
    order = _order(vector)
    chain_id = int(vector["domain"]["chainId"])
    contract = vector["domain"]["verifyingContract"]
    signable = encode_typed_data(full_message=typed_data(order, chain_id, contract))
    assert "0x" + signable.header.hex() == vector["domainSeparator"]
    assert "0x" + signable.body.hex() == vector["structHash"]
    assert "0x" + order_hash(order, chain_id, contract).hex() == vector["digest"]


def test_signature_from_the_public_test_mnemonic(vector: dict[str, Any]) -> None:
    Account.enable_unaudited_hdwallet_features()
    account = Account.from_mnemonic(
        vector["mnemonic"], account_path=f"m/44'/60'/0'/0/{vector['traderIndex']}"
    )
    assert account.address == vector["order"]["trader"]
    order = _order(vector)
    message = encode_typed_data(
        full_message=typed_data(
            order, int(vector["domain"]["chainId"]), vector["domain"]["verifyingContract"]
        )
    )
    signed = Account.sign_message(message, account.key)
    assert "0x" + signed.signature.hex() == vector["signature"]


def test_any_field_changes_the_digest(vector: dict[str, Any]) -> None:
    order = _order(vector)
    chain_id = int(vector["domain"]["chainId"])
    contract = vector["domain"]["verifyingContract"]
    base = order_hash(order, chain_id, contract)
    variants = [
        replace(order, side=0),
        replace(order, amount=order.amount + 1),
        replace(order, price_per_gram=order.price_per_gram + 10**13),
        replace(order, valid_until_day=order.valid_until_day + 1),
        replace(order, epoch=order.epoch + 1),
        replace(order, salt=order.salt + 1),
        replace(order, post_only=not order.post_only),
    ]
    digests = {order_hash(v, chain_id, contract) for v in variants}
    assert base not in digests and len(digests) == len(variants)
    assert order_hash(order, 1, contract) != base
