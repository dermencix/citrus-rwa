"""Event -> projection handlers.

Each handler mirrors what the contract did when it emitted the event, so the projection tables
end up equal to contract state. Handlers must be deterministic: they only read the event and
projection tables, never the chain.
"""

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from citrus.db.base import Base
from citrus.db.models import ChainEvent

Handler = Callable[[Session, ChainEvent], None]
HANDLERS: dict[tuple[str, str], Handler] = {}

ZERO_ADDRESS = "0x" + "0" * 40


def on(contract: str, event: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        HANDLERS[(contract, event)] = fn
        return fn

    return register


def get_or_create[M: Base](
    session: Session, model: type[M], defaults: dict[str, Any] | None = None, **pk: Any
) -> M:
    row = session.get(model, pk if len(pk) > 1 else next(iter(pk.values())))
    if row is None:
        row = model(**pk, **(defaults or {}))
        session.add(row)
        session.flush()
    return row


def handler_for(contract: str, event: str) -> Handler | None:
    return HANDLERS.get((contract, event))


# Import modules for their @on registrations.
from citrus.indexer.handlers import clock, feed, hal, harvest, market, roles, seasons, sim, trees  # noqa: E402

__all__ = [
    "HANDLERS",
    "ZERO_ADDRESS",
    "clock",
    "feed",
    "get_or_create",
    "hal",
    "handler_for",
    "harvest",
    "market",
    "on",
    "roles",
    "seasons",
    "sim",
    "trees",
]
