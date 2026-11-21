import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from citrus.api.chain_state import HEADERS as CHAIN_STATE_HEADERS
from citrus.api.paging import NEXT_CURSOR
from citrus.api.routers import (
    accounts,
    analytics,
    auth,
    data,
    exchange,
    lots,
    market,
    metadata,
    ml,
    plan,
    risk,
    seasons,
    system,
    trees,
    valuation,
)
from citrus.config import get_settings
from citrus.indexer.checks import service_problems

log = logging.getLogger("citrus.api")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Startup check: the API keeps serving reads, but a wrong deployments file or stale ABIs are
    logged at once instead of showing up as empty pages (`/health` repeats them)."""
    for problem in service_problems(get_settings()):
        (log.error if problem.fatal else log.warning)("startup check: %s", problem.message)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Citrus API",
        version="0.1.0",
        description="Read models of the Citrus simulation chain plus off-chain orchard data.",
        lifespan=lifespan,
    )
    # The web app (M3) calls the API with the session cookie.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.siwe_uri],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        expose_headers=[NEXT_CURSOR, *CHAIN_STATE_HEADERS],
    )
    for module in (
        system,
        auth,
        trees,
        seasons,
        lots,
        market,
        exchange,
        accounts,
        analytics,
        data,
        ml,
        risk,
        plan,
        valuation,
        metadata,
    ):
        app.include_router(module.router)
    return app


app = create_app()
