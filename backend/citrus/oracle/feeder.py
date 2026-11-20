"""Price feeder: an off-chain actor that signs reference prices with EIP-712 and relays them to
CitrusPriceFeed (design doc §11.4, ADR-0003).

Like `citrus simulate`, this is a local actor tool: it only runs on Anvil (31337), signs with an
unlocked Anvil account via `eth_signTypedData_v4` and holds no private key. The data behind each
report is stored off-chain in `feed_evidence`; its keccak hash is the report's `sourceHash`.
"""

from dataclasses import dataclass
from typing import Any, Literal

from hexbytes import HexBytes
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from web3 import Web3

from citrus.chain.registry import Registry, RpcError, call, encode_call, rpc, send_transaction
from citrus.db.models import FeedEvidence
from citrus.db.session import session_scope
from citrus.domain.evidence import evidence_hash

ANVIL_CHAIN_ID = 31337
BPS = 10_000

REPORT_TYPES = {
    "EIP712Domain": [
        {"name": "name", "type": "string"},
        {"name": "version", "type": "string"},
        {"name": "chainId", "type": "uint256"},
        {"name": "verifyingContract", "type": "address"},
    ],
    "Report": [
        {"name": "cropId", "type": "uint16"},
        {"name": "grade", "type": "uint8"},
        {"name": "day", "type": "uint32"},
        {"name": "pricePerGram", "type": "uint256"},
        {"name": "sourceHash", "type": "bytes32"},
    ],
}


class FeederError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Report:
    crop_id: int
    grade: int
    day: int
    price_per_gram: int
    source_hash: str  # 0x-prefixed 32 bytes

    def as_tuple(self) -> tuple[int, int, int, int, bytes]:
        return (self.crop_id, self.grade, self.day, self.price_per_gram, bytes(HexBytes(self.source_hash)))


def typed_data(chain_id: int, feed_address: str, r: Report) -> dict[str, Any]:
    return {
        "types": REPORT_TYPES,
        "primaryType": "Report",
        "domain": {
            "name": "CitrusPriceFeed",
            "version": "1",
            "chainId": chain_id,
            "verifyingContract": Web3.to_checksum_address(feed_address),
        },
        "message": {
            "cropId": r.crop_id,
            "grade": r.grade,
            "day": r.day,
            "pricePerGram": str(r.price_per_gram),
            "sourceHash": r.source_hash,
        },
    }


Path = Literal["submit", "admin"]


def _custom_error(fn: Any, message: str) -> str:
    """` (ErrorName)` if `message` carries the selector of one of the contract's custom errors."""
    for item in fn.contract_abi:
        if item.get("type") != "error":
            continue
        signature = f"{item['name']}({','.join(i['type'] for i in item.get('inputs', []))})"
        if Web3.keccak(text=signature)[:4].hex().removeprefix("0x") in message.lower():
            return f" ({item['name']})"
    return ""


class Feeder:
    def __init__(self, registry: Registry, engine: Engine, signer: str, *, admin: str | None = None) -> None:
        if registry.deployment.chain_id != ANVIL_CHAIN_ID or registry.w3.eth.chain_id != ANVIL_CHAIN_ID:
            raise FeederError("the feeder only runs on a local Anvil chain (31337)")
        self.w3 = registry.w3
        self.engine = engine
        self.feed = registry.contract("CitrusPriceFeed")
        self.hal = registry.contract("HalBuyer")
        self.clock = registry.contract("SimClock")
        self.signer = Web3.to_checksum_address(signer)
        self.admin = Web3.to_checksum_address(admin) if admin else None
        self.tx_count = 0
        self.last_tx = ""  # hash of the last transaction sent

    def store_evidence(self, payload: dict[str, Any]) -> str:
        source_hash = evidence_hash(payload)
        with session_scope(self.engine) as s:
            s.execute(
                insert(FeedEvidence)
                .values(source_hash=source_hash, payload=payload)
                .on_conflict_do_nothing(index_elements=["source_hash"])
            )
        return source_hash

    def sign(self, r: Report) -> bytes:
        data = typed_data(self.w3.eth.chain_id, self.feed.address, r)
        response = self.w3.provider.make_request("eth_signTypedData_v4", [self.signer, data])  # type: ignore[arg-type]
        result = response.get("result")
        if "error" in response or result is None:
            raise FeederError(f"signing failed: {response.get('error')}")
        signature = bytes(HexBytes(result))
        digest = bytes(self._read(self.feed.functions.digest(r.as_tuple())))
        recovered = self.w3.eth.account._recover_hash(digest, signature=signature)  # type: ignore[attr-defined]
        if recovered != self.signer:
            raise FeederError("signature does not recover to the feeder (domain mismatch?)")
        return signature

    def within_deviation(self, r: Report) -> bool:
        previous, _, _ = self._read(self.feed.functions.latest(r.crop_id, r.grade))
        if previous == 0:
            return True
        max_bps = self._read(self.feed.functions.maxDeviationBps())
        return abs(r.price_per_gram - previous) * BPS <= previous * max_bps

    def publish(self, r: Report, *, admin_reason: str | None = None) -> Path:
        """Signs and relays the report. A jump over the deviation limit is refused unless the caller
        gives `admin_reason`: then the oracle admin writes it instead (flagged on chain). The admin
        path is never taken on the caller's behalf without one."""
        if self.within_deviation(r):
            signature = self.sign(r)
            self._send(self.feed.functions.submit(r.as_tuple(), signature), self.signer)
            return "submit"
        if not (admin_reason and admin_reason.strip()):
            raise FeederError(
                f"price jump over the deviation limit for crop {r.crop_id} grade {r.grade}; "
                "only the oracle admin can write it (give a reason to take that path)"
            )
        if self.admin is None:
            raise FeederError(
                f"price jump over the deviation limit for {r.crop_id}/{r.grade} and no oracle admin"
            )
        self._send(self.feed.functions.adminSubmit(r.as_tuple()), self.admin)
        return "admin"

    def sync_hal(self, crop_id: int, grade: int, caller: str | None = None) -> str:
        """Copies the feed's latest price for (crop, grade) into the Hal; returns the tx hash. A
        separate transaction from the report: after a failed sync, run it again on its own."""
        return self._send(
            self.hal.functions.syncFromFeed(crop_id, grade), Web3.to_checksum_address(caller or self.signer)
        )

    def latest(self, crop_id: int, grade: int) -> tuple[int, int, str]:
        """The feed's latest (price per gram, day, source hash) for (crop, grade); price 0 if none."""
        price, day, source_hash = self._read(self.feed.functions.latest(crop_id, grade))
        return int(price), int(day), "0x" + bytes(source_hash).hex()

    def today(self) -> int:
        """The chain's SimClock day: the day a report published now carries."""
        return int(self._read(self.clock.functions.today()))

    def hal_reference(self, crop_id: int, grade: int) -> int:
        """The Hal's current reference price per gram for (crop, grade)."""
        return int(self._read(self.hal.functions.product(crop_id, grade))[0])

    def _send(self, fn: Any, sender: str) -> str:
        # Raw JSON-RPC, as the simulation sends (citrus.chain.registry.transact). A call that would
        # revert is refused by the node's estimate; name the contract's custom error if it is one.
        try:
            tx_hash, ok = send_transaction(self.w3, fn, sender)
        except RpcError as exc:
            raise FeederError(f"{fn.fn_name} reverted{_custom_error(fn, str(exc))}") from exc
        if not ok:
            # Anvil mines a reverting transaction; replaying it as a call returns the revert data.
            try:
                rpc(
                    self.w3,
                    "eth_call",
                    [{"from": sender, "to": fn.address, "data": encode_call(fn)}, "latest"],
                )
                reason = ""
            except RpcError as exc:
                reason = _custom_error(fn, str(exc))
            raise FeederError(f"{fn.fn_name} reverted{reason}; tx {tx_hash}")
        self.tx_count += 1
        self.last_tx = tx_hash
        return tx_hash

    def _read(self, fn: Any) -> Any:
        return call(self.w3, fn)
