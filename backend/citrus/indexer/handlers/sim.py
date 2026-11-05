from decimal import Decimal

from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, SimBalance, SimSupplyEvent
from citrus.indexer.handlers import ZERO_ADDRESS, get_or_create, on


@on("MockSIM", "Transfer")
def transfer(s: Session, e: ChainEvent) -> None:
    value = Decimal(e.args["value"])
    if e.args["from"] != ZERO_ADDRESS:
        get_or_create(s, SimBalance, {"balance": Decimal(0)}, account=e.args["from"]).balance -= value
    if e.args["to"] != ZERO_ADDRESS:
        get_or_create(s, SimBalance, {"balance": Decimal(0)}, account=e.args["to"]).balance += value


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
