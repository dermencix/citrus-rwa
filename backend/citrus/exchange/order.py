"""EIP-712 spot orders (ADR-0009): typed data, order hash and signing.

The struct, domain and hash match `CitrusSpotSettlement.hashOrder`; a shared test vector
(`contracts/test/vectors/spot_order.json`) pins the three implementations (Solidity, Python, TS).
The order hash is the EIP-712 digest and doubles as the order's id on chain (`filled`, `cancelled`).

Signing goes through `eth_signTypedData_v4` on an unlocked Anvil account (31337 only), like the price
feeder: no private key is held here.
"""

from dataclasses import dataclass
from typing import Any

from eth_account.messages import encode_typed_data
from eth_utils.crypto import keccak
from hexbytes import HexBytes
from web3 import Web3

ANVIL_CHAIN_ID = 31337
DOMAIN_NAME = "CitrusSpotSettlement"
DOMAIN_VERSION = "1"
BUY = 0
SELL = 1
PRICE_TICK = 10**13  # 0.01 SIM/kg in SIM-wei per gram
MIN_ORDER_GRAMS = 1_000

ORDER_TYPE = (
    "Order(address trader,uint8 side,uint256 lotId,uint256 amount,uint256 pricePerGram,"
    "uint32 validUntilDay,uint64 epoch,uint256 salt,bool postOnly)"
)
ORDER_TYPES: dict[str, list[dict[str, str]]] = {
    "EIP712Domain": [
        {"name": "name", "type": "string"},
        {"name": "version", "type": "string"},
        {"name": "chainId", "type": "uint256"},
        {"name": "verifyingContract", "type": "address"},
    ],
    "Order": [
        {"name": "trader", "type": "address"},
        {"name": "side", "type": "uint8"},
        {"name": "lotId", "type": "uint256"},
        {"name": "amount", "type": "uint256"},
        {"name": "pricePerGram", "type": "uint256"},
        {"name": "validUntilDay", "type": "uint32"},
        {"name": "epoch", "type": "uint64"},
        {"name": "salt", "type": "uint256"},
        {"name": "postOnly", "type": "bool"},
    ],
}


class OrderError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Order:
    trader: str
    side: int  # 0 = buy, 1 = sell
    lot_id: int
    amount: int  # grams
    price_per_gram: int  # SIM-wei per gram
    valid_until_day: int
    epoch: int
    salt: int
    post_only: bool

    def as_tuple(self) -> tuple[str, int, int, int, int, int, int, int, bool]:
        """ABI tuple for `CitrusSpotSettlement.Order`."""
        return (
            Web3.to_checksum_address(self.trader),
            self.side,
            self.lot_id,
            self.amount,
            self.price_per_gram,
            self.valid_until_day,
            self.epoch,
            self.salt,
            self.post_only,
        )

    def message(self) -> dict[str, Any]:
        # Wide integers as decimal strings: JSON-RPC clients may not keep them exact as numbers.
        return {
            "trader": Web3.to_checksum_address(self.trader),
            "side": self.side,
            "lotId": str(self.lot_id),
            "amount": str(self.amount),
            "pricePerGram": str(self.price_per_gram),
            "validUntilDay": self.valid_until_day,
            "epoch": str(self.epoch),
            "salt": str(self.salt),
            "postOnly": self.post_only,
        }


def type_hash() -> bytes:
    return keccak(text=ORDER_TYPE)


def domain(chain_id: int, contract: str) -> dict[str, Any]:
    return {
        "name": DOMAIN_NAME,
        "version": DOMAIN_VERSION,
        "chainId": chain_id,
        "verifyingContract": Web3.to_checksum_address(contract),
    }


def typed_data(order: Order, chain_id: int, contract: str) -> dict[str, Any]:
    return {
        "types": ORDER_TYPES,
        "primaryType": "Order",
        "domain": domain(chain_id, contract),
        "message": order.message(),
    }


def order_hash(order: Order, chain_id: int, contract: str) -> bytes:
    """EIP-712 digest (`hashOrder` on chain): keccak(0x1901 ‖ domainSeparator ‖ structHash)."""
    signable = encode_typed_data(full_message=typed_data(order, chain_id, contract))
    return keccak(b"\x19" + signable.version + signable.header + signable.body)


def sign_order(w3: Web3, order: Order, contract: str) -> bytes:
    """Signs with the trader's unlocked Anvil account and checks the signature recovers to it."""
    chain_id = w3.eth.chain_id
    if chain_id != ANVIL_CHAIN_ID:
        raise OrderError("orders are signed through Anvil only (31337)")
    data = typed_data(order, chain_id, contract)
    trader = Web3.to_checksum_address(order.trader)
    response = w3.provider.make_request("eth_signTypedData_v4", [trader, data])  # type: ignore[arg-type]
    result = response.get("result")
    if "error" in response or result is None:
        raise OrderError(f"signing failed: {response.get('error')}")
    signature = bytes(HexBytes(result))
    recovered = w3.eth.account._recover_hash(order_hash(order, chain_id, contract), signature=signature)  # type: ignore[attr-defined]
    if recovered != trader:
        raise OrderError("signature does not recover to the trader")
    return signature
