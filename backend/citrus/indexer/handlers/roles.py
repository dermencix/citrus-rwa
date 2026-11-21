from sqlalchemy.orm import Session
from web3 import Web3

from citrus.chain.registry import CONTRACT_NAMES
from citrus.db.models import ChainEvent, RoleAssignment
from citrus.indexer.handlers import find, on, remove

ROLE_NAMES = [
    "MINTER_ROLE",
    "SEASON_MANAGER_ROLE",
    "LOT_MANAGER_ROLE",
    "PRODUCER_ROLE",
    "AUDITOR_ROLE",
    "CLOCK_KEEPER_ROLE",
    "PRICE_SETTER_ROLE",
    "FEEDER_ROLE",
    "ORACLE_ADMIN_ROLE",
    "SETTLER_ROLE",
]
ROLE_BY_HASH = {"0x" + Web3.keccak(text=name).hex().removeprefix("0x"): name for name in ROLE_NAMES}
ROLE_BY_HASH["0x" + "00" * 32] = "DEFAULT_ADMIN_ROLE"


def role_name(role_hash: str) -> str:
    # The hash itself is stored in RoleAssignment.role; a missing name must not stop the indexer.
    return ROLE_BY_HASH.get(role_hash, "UNKNOWN_ROLE")


def _granted(s: Session, e: ChainEvent) -> None:
    key = {"contract": e.contract, "role": e.args["role"], "account": e.args["account"]}
    if find(s, RoleAssignment, key) is None:
        s.add(RoleAssignment(**key, role_name=role_name(e.args["role"])))


def _revoked(s: Session, e: ChainEvent) -> None:
    row = find(
        s, RoleAssignment, {"contract": e.contract, "role": e.args["role"], "account": e.args["account"]}
    )
    if row is not None:
        remove(s, row)


for _contract in CONTRACT_NAMES:
    on(_contract, "RoleGranted")(_granted)
    on(_contract, "RoleRevoked")(_revoked)
