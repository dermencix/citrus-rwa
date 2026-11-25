"""Event -> projection handlers.

Each handler mirrors what the contract did when it emitted the event, so the projection tables
end up equal to contract state. Handlers must be deterministic: they only read the event and
projection tables, never the chain.
"""

from collections.abc import Callable
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from citrus.chain.registry import CONTRACT_NAMES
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
    """The row with this primary key, created (pending) if it does not exist. A new row gets its
    column defaults here rather than at INSERT, so nothing has to be flushed (see `find`)."""
    row = find(session, model, pk)
    if row is None:
        row = model(**{**_column_defaults(model), **pk, **(defaults or {})})
        session.add(row)
    return row


def find[M: Base](session: Session, model: type[M], ident: Any) -> M | None:
    """`session.get` for handlers (ident: a value, a tuple in key order, or a dict), without
    flushing. Rows the session holds come from its identity map, rows added but not yet flushed
    from its new objects; only other rows are read from the database, and that read does not write
    the session's pending changes first: they cannot concern a row the session does not hold.
    During a replay most lookups miss, and a flush before each was most of the database round trips."""
    mapper = sa_inspect(model)
    keys = [str(c.key) for c in mapper.primary_key]
    if isinstance(ident, dict):
        values = [ident[k] for k in keys]
    elif isinstance(ident, tuple):
        values = list(ident)
    else:
        values = [ident]
    held = session.identity_map.get(mapper.identity_key_from_primary_key(tuple(values)))
    if held is not None:
        return held  # type: ignore[return-value]
    for obj in session.new:
        if type(obj) is model and all(getattr(obj, k) == v for k, v in zip(keys, values, strict=True)):
            return obj
    with session.no_autoflush:
        return session.get(model, values[0] if len(values) == 1 else tuple(values))


def remove(session: Session, row: Base) -> None:
    """Deletes a row, or forgets it if it was created in this flush cycle and never written."""
    if row in session.new:
        session.expunge(row)
    else:
        session.delete(row)


_DEFAULTS: dict[type, dict[str, Any]] = {}


def _column_defaults(model: type[Base]) -> dict[str, Any]:
    """Scalar Python-side column defaults (all the projection tables use), by attribute name."""
    found = _DEFAULTS.get(model)
    if found is None:
        found = {}
        for attr in sa_inspect(model).column_attrs:
            default = attr.columns[0].default
            if default is not None:
                if not default.is_scalar:
                    raise TypeError(f"{model.__name__}.{attr.key}: only scalar defaults are supported")
                found[attr.key] = default.arg  # pyright: ignore[reportAttributeAccessIssue]
        _DEFAULTS[model] = found
    return found


def handler_for(contract: str, event: str) -> Handler | None:
    return HANDLERS.get((contract, event))


# Events the projection deliberately does not follow. Anything in a contract ABI must be either
# handled or listed here: the projector stops on any other event instead of dropping it, and the
# startup check (`citrus.indexer.checks`) reports the gap before indexing starts.
IGNORED_EVENTS: dict[tuple[str, str], str] = {
    **{(c, "RoleAdminChanged"): "role hierarchy is fixed at deploy" for c in CONTRACT_NAMES},
    ("CitrusHarvestToken", "URI"): "metadata URLs are served by the API (design doc §7.5)",
    ("CitrusTreeNFT", "BaseURISet"): "metadata URLs are served by the API (design doc §7.5)",
    ("CitrusMarketplace", "FeeSet"): "the fee is part of each Trade event",
    ("CitrusMarketplace", "TreasurySet"): "the treasury is part of each SIM transfer",
    ("CitrusPriceFeed", "EIP712DomainChanged"): "the signing domain is read from the chain by the feeder",
    ("CitrusSpotSettlement", "FeeSet"): "the fee is part of each Settled event",
    ("CitrusSpotSettlement", "TreasurySet"): "the treasury is part of each SIM transfer",
    ("CitrusSpotSettlement", "EIP712DomainChanged"): "the order domain is fixed at deploy",
    # Temporary (M11.1): the fee events have handlers in M11.2. No M11.1 tool opens a fee season.
    ("CitrusSeasonManager", "ServiceFeePaid"): "M11.2 adds the handler; no M11.1 tool emits it",
    ("CitrusSeasonManager", "ShareForfeited"): "M11.2 adds the handler; no M11.1 tool emits it",
}


class UnhandledEvent(RuntimeError):
    """A stored event with neither a handler nor an IGNORED_EVENTS entry: the projection would
    silently diverge from the chain, so it stops instead."""


# Import modules for their @on registrations.
from citrus.indexer.handlers import (  # noqa: E402
    clock,
    feed,
    hal,
    harvest,
    market,
    roles,
    seasons,
    sim,
    spot,
    trees,
)

__all__ = [
    "HANDLERS",
    "IGNORED_EVENTS",
    "ZERO_ADDRESS",
    "UnhandledEvent",
    "clock",
    "feed",
    "find",
    "get_or_create",
    "hal",
    "handler_for",
    "harvest",
    "market",
    "on",
    "remove",
    "roles",
    "seasons",
    "sim",
    "spot",
    "trees",
]
