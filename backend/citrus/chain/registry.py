"""Contract addresses, ABIs and log decoding."""

import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eth_abi.abi import decode as abi_decode
from eth_abi.abi import encode as abi_encode
from eth_utils.abi import (
    event_abi_to_log_topic,
    function_signature_to_4byte_selector,
    get_abi_input_types,
    get_abi_output_types,
)
from web3 import Web3
from web3._utils.events import get_event_data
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
)
ABI_DIR = Path(__file__).parent / "abis"


def hex0x(value: bytes) -> str:
    return "0x" + bytes(value).hex()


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


class Registry:
    def __init__(self, w3: Web3, deployment: Deployment) -> None:
        self.w3 = w3
        self.deployment = deployment
        self.contracts: dict[str, Contract] = {}
        # Keyed by (address, topic0): ERC-20 and ERC-721 `Transfer` share a topic but not indexing.
        self._events: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        for name, address in deployment.addresses.items():
            abi = load_abi(name)
            self.contracts[name] = w3.eth.contract(address=address, abi=abi)  # type: ignore[call-overload]
            for item in abi:
                if item["type"] == "event" and not item.get("anonymous", False):
                    topic = hex0x(event_abi_to_log_topic(item))  # type: ignore[arg-type]
                    self._events[(address.lower(), topic)] = (name, item)

    @property
    def addresses(self) -> list[str]:
        return list(self.deployment.addresses.values())

    def contract(self, name: str) -> Contract:
        return self.contracts[name]

    def decode(self, log: LogReceipt) -> DecodedLog | None:
        topics = log["topics"]
        if not topics:
            return None
        found = self._events.get((str(log["address"]).lower(), hex0x(topics[0])))
        if found is None:
            return None
        contract, event_abi = found
        data = get_event_data(self.w3.codec, event_abi, log)  # type: ignore[arg-type]
        args = {i["name"]: to_json_value(data["args"][i["name"]], i) for i in event_abi["inputs"]}
        return DecodedLog(
            contract=contract,
            address=str(log["address"]).lower(),
            event_name=event_abi["name"],
            args=args,
            block_number=int(log["blockNumber"]),
            block_hash=hex0x(log["blockHash"]),
            tx_hash=hex0x(log["transactionHash"]),
            log_index=int(log["logIndex"]),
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


@dataclass(frozen=True)
class _Codec:
    selector: bytes
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]


_CODECS: dict[tuple[str, str], _Codec] = {}


def _codec(fn: ContractFunction) -> _Codec:
    key = (str(fn.address), str(fn.abi_element_identifier))
    codec = _CODECS.get(key)
    if codec is None:
        inputs, outputs = get_abi_input_types(fn.abi), get_abi_output_types(fn.abi)
        selector = function_signature_to_4byte_selector(f"{fn.abi['name']}({','.join(inputs)})")
        codec = _CODECS[key] = _Codec(selector, tuple(inputs), tuple(outputs))
    return codec


def _abi_arg(abi_type: str, value: Any) -> Any:
    if abi_type.startswith("bytes") and isinstance(value, str):
        return bytes.fromhex(value.removeprefix("0x"))
    return value


def call_batched(w3: Web3, fns: Sequence[ContractFunction], block: int) -> list[Any]:
    """Calls view functions at `block` in JSON-RPC batches. Same values as `fn.call(...)`, except
    addresses come back lowercase. web3 resolves each call's ABI entry from the whole contract ABI
    (thousands of keccaks per call), which costs more than the node; here each function is
    encoded once and its calls are plain abi encode/decode. A revert raises ContractLogicError for
    the whole batch, as with `batched`."""
    requests = []
    codecs = []
    for fn in fns:
        codec = _codec(fn)
        args = [_abi_arg(t, a) for t, a in zip(codec.inputs, fn.args, strict=True)]
        data = codec.selector + abi_encode(codec.inputs, args)
        requests.append(lambda to=fn.address, data=data: w3.eth.call({"to": to, "data": data}, block))
        codecs.append(codec)
    out = []
    for codec, raw in zip(codecs, batched(w3, requests), strict=True):
        values = abi_decode(codec.outputs, raw)
        out.append(values[0] if len(values) == 1 else values)
    return out
