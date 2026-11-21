from decimal import Decimal

from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, SimAllowance, SimBalance, SimSupplyEvent
from citrus.indexer.handlers import ZERO_ADDRESS, find, get_or_create, on

UNLIMITED = 2**256 - 1  # an allowance OZ never lowers


def spend_allowance(s: Session, owner: str, spender: str, amount: int) -> None:
    """What `transferFrom` did to `allowance(owner, spender)`; OZ v5 emits no `Approval` for it."""
    row = find(s, SimAllowance, (owner, spender))
    if row is None:
        raise LookupError(f"no SIM allowance {owner} -> {spender} projected (transferFrom would revert)")
    current = int(row.amount)
    if current == UNLIMITED:
        return
    if amount > current:
        raise ValueError(f"SIM allowance {owner} -> {spender} below a spend of {amount}")
    row.amount = Decimal(current - amount)


@on("MockSIM", "Approval")
def approval(s: Session, e: ChainEvent) -> None:
    value = Decimal(e.args["value"])
    row = get_or_create(s, SimAllowance, {"amount": value}, owner=e.args["owner"], spender=e.args["spender"])
    row.amount = value


def _add(s: Session, account: str, delta: int) -> None:
    # Integer arithmetic: Decimal arithmetic rounds to 28 significant digits by default, and SIM-wei
    # balances can be any uint256 (Decimal(int) itself is exact).
    row = get_or_create(s, SimBalance, {"balance": Decimal(0)}, account=account)
    row.balance = Decimal(int(row.balance) + delta)


@on("MockSIM", "Transfer")
def transfer(s: Session, e: ChainEvent) -> None:
    value = int(e.args["value"])
    if e.args["from"] != ZERO_ADDRESS:
        _add(s, e.args["from"], -value)
    if e.args["to"] != ZERO_ADDRESS:
        _add(s, e.args["to"], value)


@on("MockSIM", "SimMinted")
def minted(s: Session, e: ChainEvent) -> None:
    s.add(
        SimSupplyEvent(
            block_number=e.block_number,
            log_index=e.log_index,
            to=e.args["to"],
            amount=Decimal(e.args["amount"]),
            reason=e.args["reason"],
        )
    )
