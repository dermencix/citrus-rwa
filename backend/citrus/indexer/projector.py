"""Stage 2: apply chain_events in (block, log_index) order to the projection tables."""

from sqlalchemy import delete, select, tuple_
from sqlalchemy.orm import Session

from citrus.db.models import PROJECTION_TABLES, ChainEvent
from citrus.indexer.handlers import IGNORED_EVENTS, UnhandledEvent, handler_for
from citrus.indexer.ingest import get_state


def project(s: Session, chain_id: int, *, batch_size: int = 1_000) -> int:
    """Applies events after the projection cursor. The caller commits, so events and cursor move
    together: a crash leaves both at the previous commit."""
    state = get_state(s, chain_id)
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
                handler(s, event)
                s.flush()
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
