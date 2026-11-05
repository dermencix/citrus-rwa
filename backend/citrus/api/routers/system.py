from fastapi import APIRouter
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.deps import Db, SettingsDep, scenario, today
from citrus.api.views import wei
from citrus.chain.registry import make_web3
from citrus.db.models import IndexerState, SimBalance, SimSupplyEvent
from citrus.domain.calendar import day_to_date

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/clock")
def clock(db: Db) -> schemas.ClockOut:
    day = today(db)
    sc = scenario(db)
    return schemas.ClockOut(day=day, date=day_to_date(sc.start_date, day) if sc else None)


@router.get("/indexer/status")
def indexer_status(db: Db, settings: SettingsDep) -> schemas.IndexerStatusOut:
    state = db.get(IndexerState, settings.chain_id)
    try:
        head: int | None = make_web3(settings.rpc_url).eth.block_number
    except Exception:  # node down: still report the database side
        head = None
    last = state.last_ingested_block if state else None
    return schemas.IndexerStatusOut(
        chain_id=settings.chain_id,
        head_block=head,
        last_ingested_block=last,
        projected_block=state.projected_block if state else -1,
        projected_log_index=state.projected_log_index if state else -1,
        lag_blocks=head - last if head is not None and last is not None else None,
    )


@router.get("/sim/supply")
def sim_supply(db: Db) -> schemas.SimSupplyOut:
    total = sum((row.balance for row in db.scalars(select(SimBalance))), start=0)
    mints = db.scalars(select(SimSupplyEvent).order_by(SimSupplyEvent.block_number, SimSupplyEvent.log_index))
    return schemas.SimSupplyOut(
        total_supply=wei(total),
        mints=[
            schemas.SimMintOut(block_number=m.block_number, to=m.to, amount=wei(m.amount), reason=m.reason)
            for m in mints
        ],
    )
