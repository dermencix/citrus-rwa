from collections.abc import Callable, Iterator
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Response, status
from fastapi import Path as PathParam
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from citrus.api.chain_state import read_chain_state
from citrus.auth.sessions import session_address
from citrus.chain.registry import Deployment, DeploymentError
from citrus.config import Settings, get_settings
from citrus.db.models import RoleAssignment, Scenario, SimClockState
from citrus.db.session import get_engine, make_sessionmaker


def begin_snapshot(session: Session) -> None:
    """One snapshot per transaction: an endpoint that runs several SELECTs must not straddle an
    indexer commit (e.g. a claim seen in `claimables` but not yet in `lot_balances`). Called again
    after a rollback, because the next transaction gets a fresh connection."""
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})


def request_session(engine: Engine) -> Iterator[Session]:
    session = make_sessionmaker(engine)()
    begin_snapshot(session)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    yield from request_session(get_engine())


SESSION_COOKIE = "citrus_session"


@lru_cache(maxsize=8)
def _deployment(path: str, mtime_ns: int) -> Deployment:
    return Deployment.from_file(Path(path))


def get_deployment(settings: Annotated[Settings, Depends(get_settings)]) -> Deployment:
    """Keyed on the file's modification time: a redeploy (dev-reset rewrites the file with new
    addresses) is picked up without restarting the API."""
    path = settings.deployments_file
    try:
        mtime_ns = path.stat().st_mtime_ns
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"no deployments file at {path}") from exc
    try:
        return _deployment(str(path), mtime_ns)
    except DeploymentError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


def read_db(
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Session:
    """The request's session, and headers saying which chain state it reflects (`chain_state`).
    Read first, so it comes from the same snapshot as everything the endpoint reads."""
    read_chain_state(db, settings.chain_id).apply(response)
    return db


Db = Annotated[Session, Depends(read_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
DeploymentDep = Annotated[Deployment, Depends(get_deployment)]


def today(s: Session) -> int:
    clock = s.get(SimClockState, 1)
    return clock.today if clock else 0


def scenario(s: Session) -> Scenario | None:
    return s.get(Scenario, 1)


def roles_of(s: Session, address: str) -> list[RoleAssignment]:
    return list(s.scalars(select(RoleAssignment).where(RoleAssignment.account == address)))


def optional_user(db: Db, token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None) -> str | None:
    return session_address(db, token) if token else None


def current_user(user: Annotated[str | None, Depends(optional_user)]) -> str:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sign in required")
    return user


CurrentUser = Annotated[str, Depends(current_user)]


def require_role(role_name: str, contract: str = "CitrusSeasonManager") -> Callable[..., str]:
    """Authorizes from the on-chain role projection: the chain is the source of truth."""

    def dependency(db: Db, user: CurrentUser) -> str:
        if not any(r.contract == contract and r.role_name == role_name for r in roles_of(db, user)):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"{role_name} required")
        return user

    return dependency


# Contract integer ranges (M2 review): out-of-range input is a 422, never a database error (500).
UINT16_MAX = 2**16 - 1
UINT32_MAX = 2**32 - 1
UINT64_MAX = 2**64 - 1
UINT256_MAX = 2**256 - 1
IdPath = Annotated[int, PathParam(ge=0, le=UINT256_MAX)]  # tree, lot, season, report, listing ids (uint256)
