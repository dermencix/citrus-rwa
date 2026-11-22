"""Sending transactions as a local actor tool (price feeder, market maker): from an unlocked Anvil
account, through raw JSON-RPC, with a revert named by the contract's custom error when it is one."""

import re
from typing import Any

from web3 import Web3

from citrus.chain.registry import RpcError, encode_call, rpc, send_transaction


class TxReverted(RuntimeError):
    """A transaction the node refused (estimate) or mined as reverted."""

    def __init__(self, message: str, *, error: str = "", tx_hash: str | None = None) -> None:
        super().__init__(message)
        self.error = error  # the custom error's name, "" if not one of the contract's
        self.tx_hash = tx_hash


def custom_error_name(fn: Any, message: str) -> str:
    """The name of the contract's custom error whose selector `message` carries, or ""."""
    for item in fn.contract_abi:
        if item.get("type") != "error":
            continue
        signature = f"{item['name']}({','.join(i['type'] for i in item.get('inputs', []))})"
        if Web3.keccak(text=signature)[:4].hex().removeprefix("0x") in message.lower():
            return str(item["name"])
    return ""


def _selector(message: str) -> str:
    """The 4-byte selector of revert data in a node's error message (another contract's error)."""
    match = re.search(r"0x[0-9a-fA-F]{8}", message)
    return match.group(0) if match else ""


def send_checked(w3: Web3, fn: Any, sender: str) -> str:
    """Sends `fn` from `sender` and returns the transaction hash; raises TxReverted, naming the
    custom error when the revert data carries one."""
    try:
        tx_hash, ok = send_transaction(w3, fn, sender)
    except RpcError as exc:
        name = custom_error_name(fn, str(exc))
        raise TxReverted(f"{fn.fn_name} reverted{f' ({name})' if name else ''}", error=name) from exc
    if ok:
        return tx_hash
    # Anvil mines a reverting transaction; replaying it as a call returns the revert data.
    name = ""
    try:
        rpc(w3, "eth_call", [{"from": sender, "to": fn.address, "data": encode_call(fn)}, "latest"])
    except RpcError as exc:
        name = custom_error_name(fn, str(exc)) or _selector(str(exc))
    raise TxReverted(
        f"{fn.fn_name} reverted{f' ({name})' if name else ''}; tx {tx_hash}", error=name, tx_hash=tx_hash
    )
