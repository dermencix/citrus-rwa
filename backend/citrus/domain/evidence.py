"""Harvest report evidence: the full document stays off-chain, its hash goes on chain."""

import json
from typing import Any

from web3 import Web3


def evidence_hash(payload: dict[str, Any]) -> str:
    """keccak256 of canonical JSON; the producer passes this as `reportHash` to submitReport."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "0x" + Web3.keccak(text=canonical).hex().removeprefix("0x")
