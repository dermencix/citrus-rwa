"""Contract addresses, ABIs and log decoding."""

import json
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eth_abi.abi import decode as abi_decode
from eth_abi.abi import encode as abi_encode
from eth_abi.exceptions import DecodingError
from eth_utils.abi import (
    collapse_if_tuple,
    event_abi_to_log_topic,
    function_signature_to_4byte_selector,
    get_abi_input_types,
    get_abi_output_types,
)
from web3 import Web3
from web3.contract import Contract
from web3.contract.contract import ContractFunction
from web3.types import LogReceipt, RPCEndpoint

CONTRACT_NAMES = (
    "SimClock",
    "MockSIM",
    "CitrusTreeNFT",
    "CitrusHarvestToken",
    "CitrusSeasonManager",
    "CitrusMarketplace",
    "HalBuyer",
    "CitrusPriceFeed",
    "CitrusSpotSettlement",
)
ABI_DIR = Path(__file__).parent / "abis"


def hex0x(value: bytes | str) -> str:
    """0x-hex of bytes; a hex string as it comes from raw JSON-RPC is only lowercased."""
    if isinstance(value, str):
        return value.lower()
    return "0x" + bytes(value).hex()


def raw_bytes(value: bytes | str) -> bytes:
    return bytes.fromhex(value.removeprefix("0x")) if isinstance(value, str) else bytes(value)


def raw_int(value: int | str) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


def load_abi(name: str) -> list[dict[str, Any]]:
    return json.loads((ABI_DIR / f"{name}.json").read_text(encoding="utf-8"))


def sync_abis(contracts_out_dir: Path) -> list[Path]:
    """Copies only the ABIs from Foundry build output, so the backend doesn't need `forge build`."""
    ABI_DIR.mkdir(exist_ok=True)
    written = []
    for name in CONTRACT_NAMES:
        artifact = json.loads(
            (contracts_out_dir / f"{name}.sol" / f"{name}.json").read_text(encoding="utf-8")
        )
        target = ABI_DIR / f"{name}.json"
        target.write_text(json.dumps(artifact["abi"], indent=2) + "\n", encoding="utf-8")
        written.append(target)
    return written


@dataclass(frozen=True)
class Deployment:
    chain_id: int
    start_block: int
    addresses: dict[str, str]

    @classmethod
    def from_file(cls, path: Path) -> Deployment:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            missing = [name for name in CONTRACT_NAMES if name not in data]
            if missing or "chainId" not in data:
                raise DeploymentError(f"{path} lacks {', '.join(missing or ['chainId'])}; redeploy")
            return cls(
                chain_id=int(data["chainId"]),
                start_block=int(data.get("startBlock", 0)),
                addresses={name: Web3.to_checksum_address(data[name]) for name in CONTRACT_NAMES},
            )
        except FileNotFoundError as exc:
            raise DeploymentError(f"no deployments file at {path}; deploy first (dev-reset)") from exc
        except (ValueError, TypeError) as exc:
            raise DeploymentError(f"invalid deployments file {path}: {exc}") from exc


class DeploymentError(RuntimeError):
    """The deployments file is missing, incomplete or malformed."""


@dataclass(frozen=True)
class DecodedLog:
    contract: str
    address: str
    event_name: str
    args: dict[str, Any]
    block_number: int
    block_hash: str
    tx_hash: str
    log_index: int


def to_json_value(value: Any, abi_input: Mapping[str, Any]) -> Any:
    """ABI value -> JSON-safe value: uints as decimal strings, bytes as 0x-hex, addresses lowercase."""
    abi_type: str = abi_input["type"]
    if abi_type.endswith("]"):
        item_input = {**abi_input, "type": abi_type[: abi_type.rindex("[")]}
        return [to_json_value(v, item_input) for v in value]
    if abi_type == "tuple":
        components: Sequence[Mapping[str, Any]] = abi_input["components"]
        if isinstance(value, Mapping):
            return {c["name"]: to_json_value(value[c["name"]], c) for c in components}
        return {c["name"]: to_json_value(v, c) for c, v in zip(components, value, strict=True)}
    if abi_type == "address":
        return str(value).lower()
    if abi_type == "bool":
        return bool(value)
    if abi_type.startswith(("uint", "int")):
        return str(int(value))
    if abi_type.startswith("bytes"):
        return hex0x(value)
    return value


def _is_dynamic(abi_type: str) -> bool:
    return abi_type in ("string", "bytes") or abi_type.endswith("]") or abi_type.startswith("(")


@dataclass(frozen=True)
class _EventCodec:
    """One event's ABI, prepared once: decoding a log is then plain eth_abi on its topics and data
    (web3's `get_event_data` re-derives all of this for every log, most of an ingest's CPU time)."""

    contract: str
    name: str
    inputs: tuple[Mapping[str, Any], ...]
    indexed_types: tuple[str, ...]
    data_types: tuple[str, ...]

    @classmethod
    def of(cls, contract: str, event_abi: Mapping[str, Any]) -> _EventCodec:
        inputs = tuple(event_abi["inputs"])
        return cls(
            contract,
            event_abi["name"],
            inputs,
            tuple(collapse_if_tuple(dict(i)) for i in inputs if i.get("indexed")),
            tuple(collapse_if_tuple(dict(i)) for i in inputs if not i.get("indexed")),
        )

    def args(self, topics: Sequence[bytes], data: bytes) -> dict[str, Any] | None:
        """JSON-safe arguments by name, or None if the log does not fit this ABI."""
        if len(topics) != len(self.indexed_types):
            return None
        # An indexed dynamic value is stored as its keccak hash: the topic itself is the value.
        indexed = iter(
            topic if _is_dynamic(t) else abi_decode([t], topic)[0]
            for t, topic in zip(self.indexed_types, topics, strict=True)
        )
        try:
            unindexed = iter(abi_decode(self.data_types, data))
        except DecodingError:  # data does not match the ABI (e.g. same topic, other indexing)
            return None
        out: dict[str, Any] = {}
        for i in self.inputs:
            value = next(indexed) if i.get("indexed") else next(unindexed)
            if i.get("indexed") and _is_dynamic(collapse_if_tuple(dict(i))):
                out[i["name"]] = hex0x(value)
            else:
                out[i["name"]] = to_json_value(value, i)
        return out


class Registry:
    def __init__(self, w3: Web3, deployment: Deployment) -> None:
        self.w3 = w3
        self.deployment = deployment
        self.contracts: dict[str, Contract] = {}
        # Keyed by (address, topic0): ERC-20 and ERC-721 `Transfer` share a topic but not indexing.
        self._events: dict[tuple[str, str], _EventCodec] = {}
        for name, address in deployment.addresses.items():
            abi = load_abi(name)
            self.contracts[name] = w3.eth.contract(address=address, abi=abi)  # type: ignore[call-overload]
            for item in abi:
                if item["type"] == "event" and not item.get("anonymous", False):
                    topic = hex0x(event_abi_to_log_topic(item))  # type: ignore[arg-type]
                    self._events[(address.lower(), topic)] = _EventCodec.of(name, item)

    @property
    def addresses(self) -> list[str]:
        return list(self.deployment.addresses.values())

    def contract(self, name: str) -> Contract:
        return self.contracts[name]

    def decode(self, log: LogReceipt | Mapping[str, Any]) -> DecodedLog | None:
        """Our contracts' log, from web3 (bytes) or raw JSON-RPC (hex strings); None if unknown."""
        topics = log["topics"]
        if not topics:
            return None
        codec = self._events.get((str(log["address"]).lower(), hex0x(topics[0])))
        if codec is None:
            return None
        args = codec.args([raw_bytes(t) for t in topics[1:]], raw_bytes(log["data"]))
        if args is None:
            return None
        return DecodedLog(
            contract=codec.contract,
            address=str(log["address"]).lower(),
            event_name=codec.name,
            args=args,
            block_number=raw_int(log["blockNumber"]),
            block_hash=hex0x(log["blockHash"]),
            tx_hash=hex0x(log["transactionHash"]),
            log_index=raw_int(log["logIndex"]),
        )


def make_web3(rpc_url: str, timeout: float = 30) -> Web3:
    return Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": timeout}))


@contextmanager
def chain_id_cached(w3: Web3) -> Iterator[None]:
    """web3's validation middleware asks the node for its chain id around every eth_call (two
    requests per call). For a bounded piece of work on one chain, such as a verify pass, the answer
    is cached and dropped afterwards, so a long-running process still notices a node swapped under it."""
    provider = w3.provider
    saved = (provider.cache_allowed_requests, provider.cacheable_requests)
    provider.cache_allowed_requests = True
    provider.cacheable_requests = {RPCEndpoint("eth_chainId")}
    try:
        yield
    finally:
        provider.cache_allowed_requests, provider.cacheable_requests = saved
        provider._request_cache.clear()  # pyright: ignore[reportAttributeAccessIssue]


def batched(w3: Web3, requests: Sequence[Callable[[], Any]], *, size: int = 500) -> list[Any]:
    """Runs independent read requests as JSON-RPC batches of `size` (one HTTP round trip each)
    instead of one request at a time. Results come back in order; a missing block or transaction
    raises the same web3 exception as the single request would."""
    out: list[Any] = []
    for lo in range(0, len(requests), size):
        with w3.batch_requests() as batch:
            for request in requests[lo : lo + size]:
                batch.add(request())
            out.extend(batch.execute())
    return out


class RpcError(RuntimeError):
    """The node answered a raw JSON-RPC request with an error."""


def rpc(w3: Web3, method: str, params: list[Any]) -> Any:
    """One raw JSON-RPC request: the node's JSON result as is (hex strings), without web3's
    response formatting, which costs more than the request for large results such as logs."""
    response = w3.provider.make_request(RPCEndpoint(method), params)
    if "error" in response:
        raise RpcError(f"{method}: {response['error']}")
    return response.get("result")


def rpc_batch(w3: Web3, method: str, params: Sequence[list[Any]], *, size: int = 500) -> list[Any]:
    """Many raw requests of one method in JSON-RPC batches of `size`; results in order, None where
    the node has nothing (e.g. an unknown transaction)."""
    out: list[Any] = []
    for lo in range(0, len(params), size):
        requests = [(RPCEndpoint(method), p) for p in params[lo : lo + size]]
        responses = w3.provider.make_batch_request(requests)  # pyright: ignore[reportAttributeAccessIssue]
        if not isinstance(responses, list):  # the whole batch was refused
            raise RpcError(f"{method} batch: {responses.get('error')}")
        for response in sorted(responses, key=lambda r: r["id"]):
            if "error" in response:
                raise RpcError(f"{method}: {response['error']}")
            out.append(response.get("result"))
    return out


@dataclass(frozen=True)
class _Codec:
    selector: bytes
    inputs: tuple[Mapping[str, Any], ...]
    input_types: tuple[str, ...]
    outputs: tuple[Mapping[str, Any], ...]
    output_types: tuple[str, ...]


_CODECS: dict[tuple[str, str], _Codec] = {}


def _codec(fn: ContractFunction) -> _Codec:
    """A function's selector and ABI types, worked out once per contract function. web3 resolves
    the ABI entry from the whole contract ABI on every call (thousands of keccaks per call), which
    costs more than the node answering it."""
    key = (str(fn.address), str(fn.abi_element_identifier))
    codec = _CODECS.get(key)
    if codec is None:
        inputs, outputs = get_abi_input_types(fn.abi), get_abi_output_types(fn.abi)
        selector = function_signature_to_4byte_selector(f"{fn.abi['name']}({','.join(inputs)})")
        codec = _CODECS[key] = _Codec(
            selector,
            tuple(fn.abi.get("inputs", ())),
            tuple(inputs),
            tuple(fn.abi.get("outputs", ())),
            tuple(outputs),
        )
    return codec


def _to_abi(abi_input: Mapping[str, Any], value: Any) -> Any:
    """A Python argument as eth_abi takes it (web3 accepts more): hex strings for bytes, dicts or
    lists for structs."""
    abi_type: str = abi_input["type"]
    if abi_type.endswith("]"):
        item = {**abi_input, "type": abi_type[: abi_type.rindex("[")]}
        return [_to_abi(item, v) for v in value]
    if abi_type == "tuple":
        components = abi_input["components"]
        if isinstance(value, Mapping):
            value = [value[c["name"]] for c in components]
        return tuple(_to_abi(c, v) for c, v in zip(components, value, strict=True))
    if abi_type.startswith("bytes") and isinstance(value, str):
        return bytes.fromhex(value.removeprefix("0x"))
    return value


def _from_abi(abi_output: Mapping[str, Any], value: Any) -> Any:
    """An eth_abi result as web3 returns it: checksum addresses, lists for arrays, tuples for
    structs."""
    abi_type: str = abi_output["type"]
    if abi_type.endswith("]"):
        item = {**abi_output, "type": abi_type[: abi_type.rindex("[")]}
        return [_from_abi(item, v) for v in value]
    if abi_type == "tuple":
        return tuple(_from_abi(c, v) for c, v in zip(abi_output["components"], value, strict=True))
    if abi_type == "address":
        return Web3.to_checksum_address(value)
    return value


def encode_call(fn: ContractFunction) -> str:
    """The calldata of a contract function call, 0x-hex."""
    if fn.kwargs:
        raise TypeError(f"{fn.fn_name}: pass arguments positionally")
    codec = _codec(fn)
    args = [_to_abi(i, a) for i, a in zip(codec.inputs, fn.args, strict=True)]
    return hex0x(codec.selector + abi_encode(codec.input_types, args))


def decode_result(fn: ContractFunction, raw: bytes | str) -> Any:
    """A call's return data decoded the way `fn.call()` returns it: the value itself for one
    output, a list for several."""
    codec = _codec(fn)
    values = abi_decode(codec.output_types, raw_bytes(raw))
    decoded = [_from_abi(o, v) for o, v in zip(codec.outputs, values, strict=True)]
    return decoded[0] if len(decoded) == 1 else decoded


def call(w3: Web3, fn: ContractFunction, block: int | str = "latest") -> Any:
    """`fn.call()` as one raw eth_call (see `_codec`); a revert raises RpcError."""
    block_id = hex(block) if isinstance(block, int) else block
    return decode_result(fn, rpc(w3, "eth_call", [{"to": fn.address, "data": encode_call(fn)}, block_id]))


def transact(w3: Web3, fn: ContractFunction, sender: str) -> bool:
    """Sends `fn` from an unlocked node account (local Anvil) as a raw eth_sendTransaction and
    returns whether it succeeded. The node fills in gas and fees itself, so the estimate and fee
    lookups web3 makes first (three requests per transaction) are not needed; a call that would
    revert is refused by the node's own estimate (RpcError), as web3's would."""
    return send_transaction(w3, fn, sender)[1]


def send_transaction(w3: Web3, fn: ContractFunction, sender: str) -> tuple[str, bool]:
    """`transact` that also returns the transaction hash."""
    tx_hash = rpc(w3, "eth_sendTransaction", [{"from": sender, "to": fn.address, "data": encode_call(fn)}])
    receipt = rpc(w3, "eth_getTransactionReceipt", [tx_hash])
    while receipt is None:  # not mined yet (automine answers at once; interval mining does not)
        time.sleep(0.05)
        receipt = rpc(w3, "eth_getTransactionReceipt", [tx_hash])
    return str(tx_hash), raw_int(receipt["status"]) == 1


def call_batched(w3: Web3, fns: Sequence[ContractFunction], block: int) -> list[Any]:
    """Calls view functions at `block` in JSON-RPC batches, encoded as in `call`. A revert raises
    ContractLogicError for the whole batch, as with `batched`."""
    requests = [
        lambda f=f: w3.eth.call({"to": f.address, "data": encode_call(f)}, block)  # type: ignore[typeddict-item]
        for f in fns
    ]
    return [decode_result(fn, raw) for fn, raw in zip(fns, batched(w3, requests), strict=True)]
