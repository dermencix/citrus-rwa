from collections.abc import Callable, Iterator
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from fastapi import Path as PathParam
from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.auth.sessions import session_address
from citrus.chain.registry import Deployment
from citrus.config import Settings, get_settings
from citrus.db.models import RoleAssignment, Scenario, SimClockState
from citrus.db.session import get_engine, make_sessionmaker


def get_db() -> Iterator[Session]:
    session = make_sessionmaker(get_engine())()
    # One snapshot per request: an endpoint that runs several SELECTs must not straddle an
    # indexer commit (e.g. a claim seen in `claimables` but not yet in `lot_balances`).
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


SESSION_COOKIE = "citrus_session"


@lru_cache
def _deployment(path: str) -> Deployment:
    return Deployment.from_file(Path(path))


def get_deployment(settings: Annotated[Settings, Depends(get_settings)]) -> Deployment:
    return _deployment(str(settings.deployments_file))


Db = Annotated[Session, Depends(get_db)]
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
