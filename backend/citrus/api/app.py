from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from citrus.api.routers import (
    accounts,
    analytics,
    auth,
    data,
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


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Citrus API",
        version="0.1.0",
        description="Read models of the Citrus simulation chain plus off-chain orchard data.",
    )
    # The web app (M3) calls the API with the session cookie.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.siwe_uri],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    for module in (
        system,
        auth,
        trees,
        seasons,
        lots,
        market,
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
