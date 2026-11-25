from fastapi import APIRouter
from sqlalchemy import select

from citrus.api import schemas
from citrus.api.chain_state import read_chain_state
from citrus.api.deps import Db, DeploymentDep, SettingsDep, scenario, today
from citrus.api.views import wei
from citrus.chain.registry import make_web3
from citrus.db.models import Actor, Crop, IndexerState, SimBalance, SimSupplyEvent
from citrus.domain.calendar import day_to_date
from citrus.indexer.checks import service_problems

router = APIRouter(tags=["system"])


@router.get("/health")
def health(settings: SettingsDep) -> schemas.HealthOut:
    """Always 200 while the API runs; `degraded` lists what the startup check finds now (wrong
    deployments file, stale ABIs, unhandled events, node offline)."""
    problems = service_problems(settings)
    return schemas.HealthOut(
        status="degraded" if problems else "ok",
        problems=[schemas.ProblemOut(message=p.message, fatal=p.fatal) for p in problems],
    )


@router.get("/clock")
def clock(db: Db) -> schemas.ClockOut:
    day = today(db)
    sc = scenario(db)
    return schemas.ClockOut(day=day, date=day_to_date(sc.start_date, day) if sc else None)


@router.get("/config")
def config(db: Db, settings: SettingsDep, deployment: DeploymentDep) -> schemas.ConfigOut:
    """What the web app needs to talk to the chain; read at startup so redeploys need no rebuild."""
    actors = db.scalars(select(Actor).order_by(Actor.anvil_index)) if deployment.chain_id == 31337 else []
    return schemas.ConfigOut(
        chain_id=deployment.chain_id,
        rpc_url=settings.rpc_url,
        contracts={name: address.lower() for name, address in deployment.addresses.items()},
        siwe_domain=settings.siwe_domain,
        siwe_uri=settings.siwe_uri,
        actors=[
            schemas.ActorOut(
                key=a.key,
                label=a.label,
                hint=a.hint,
                address=a.address,
                kind=schemas.actor_kind(a.kind),
            )
            for a in actors
        ],
    )


@router.get("/crops")
def crops(db: Db) -> list[schemas.CropOut]:
    return [
        schemas.CropOut(
            crop_id=c.crop_id,
            code=c.code,
            name=c.name,
            variety=c.variety,
            market_source=c.market_source,
            market_note=c.market_note,
        )
        for c in db.scalars(select(Crop).order_by(Crop.crop_id))
    ]


@router.get("/indexer/status")
def indexer_status(db: Db, settings: SettingsDep) -> schemas.IndexerStatusOut:
    state = db.get(IndexerState, settings.chain_id)
    try:
        head: int | None = make_web3(settings.rpc_url).eth.block_number
    except Exception:  # node down: still report the database side
        head = None
    last = state.last_ingested_block if state else None
    chain = read_chain_state(db, settings.chain_id)
    return schemas.IndexerStatusOut(
        chain_id=settings.chain_id,
        head_block=head,
        last_ingested_block=last,
        projected_block=state.projected_block if state else -1,
        projected_log_index=state.projected_log_index if state else -1,
        as_of_block=chain.as_of_block,
        as_of_block_hash=chain.as_of_block_hash,
        sync_status=chain.sync_status,
        deployment_id=chain.deployment_id,
        lag_blocks=head - last if head is not None and last is not None else None,
    )


@router.get("/sim/supply")
def sim_supply(db: Db) -> schemas.SimSupplyOut:
    total = sum(int(row.balance) for row in db.scalars(select(SimBalance)))  # exact, not Decimal
    mints = db.scalars(select(SimSupplyEvent).order_by(SimSupplyEvent.block_number, SimSupplyEvent.log_index))
    return schemas.SimSupplyOut(
        total_supply=wei(total),
        mints=[
            schemas.SimMintOut(block_number=m.block_number, to=m.to, amount=wei(m.amount), reason=m.reason)
            for m in mints
        ],
    )
