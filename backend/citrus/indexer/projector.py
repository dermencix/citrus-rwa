"""Stage 2: apply chain_events in (block, log_index) order to the projection tables."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import delete, select, tuple_
from sqlalchemy import event as orm_event
from sqlalchemy.orm import Session

from citrus.db.models import PROJECTION_TABLES, ChainEvent, IndexerState
from citrus.indexer.handlers import IGNORED_EVENTS, UnhandledEvent, handler_for
from citrus.indexer.ingest import get_state


def project(s: Session, chain_id: int, *, batch_size: int = 1_000) -> int:
    """Applies events after the projection cursor. The caller commits, so events and cursor move
    together: a crash leaves both at the previous commit."""
    state = get_state(s, chain_id)
    with _rows_kept(s):
        return _project(s, chain_id, state, batch_size)


@contextmanager
def _rows_kept(s: Session) -> Iterator[None]:
    """The session's identity map holds rows weakly: a balance or lot row read for one event is
    usually gone by the next, and every `session.get` becomes a SELECT again (most of a replay's
    database round trips). For one projection pass the projection rows it touches stay referenced,
    so repeated lookups are answered from memory. Raw events are not kept."""
    kept: list[object] = []

    def keep(_session: Session, instance: object) -> None:
        if not isinstance(instance, ChainEvent):
            kept.append(instance)

    orm_event.listen(s, "loaded_as_persistent", keep)
    orm_event.listen(s, "pending_to_persistent", keep)
    try:
        yield
    finally:
        orm_event.remove(s, "loaded_as_persistent", keep)
        orm_event.remove(s, "pending_to_persistent", keep)


def _project(s: Session, chain_id: int, state: IndexerState, batch_size: int) -> int:
    applied = 0
    while True:
        events = s.scalars(
            select(ChainEvent)
            .where(
                ChainEvent.chain_id == chain_id,
                tuple_(ChainEvent.block_number, ChainEvent.log_index)
                > tuple_(state.projected_block, state.projected_log_index),
            )
            .order_by(ChainEvent.block_number, ChainEvent.log_index)
            .limit(batch_size)
        ).all()
        if not events:
            return applied
        for event in events:
            handler = handler_for(event.contract, event.event_name)
            if handler is not None:
                # No flush per event: the session flushes before every query (autoflush), so
                # handlers always read what earlier events wrote, and changes to the same row by
                # many events reach the database as one UPDATE.
                handler(s, event)
            elif (event.contract, event.event_name) not in IGNORED_EVENTS:
                raise UnhandledEvent(
                    f"{event.contract}.{event.event_name} at block {event.block_number} has no handler; "
                    "add one (and its verify coverage) or list it in IGNORED_EVENTS"
                )
            state.projected_block = event.block_number
            state.projected_log_index = event.log_index
            applied += 1


def reset_projections(s: Session, chain_id: int) -> None:
    for model in reversed(PROJECTION_TABLES):
        s.execute(delete(model))
    state = get_state(s, chain_id)
    state.projected_block = -1
    state.projected_log_index = -1
