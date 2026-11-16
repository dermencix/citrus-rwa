from decimal import Decimal

from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, SimBalance, SimSupplyEvent
from citrus.indexer.handlers import ZERO_ADDRESS, get_or_create, on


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
