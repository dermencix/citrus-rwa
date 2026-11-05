from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from citrus.api.app import create_app
from citrus.api.deps import get_db, get_deployment
from citrus.chain.registry import CONTRACT_NAMES, Deployment
from citrus.cli import alembic_upgrade
from citrus.config import Settings, get_settings
from citrus.db.base import Base
from citrus.db.session import make_sessionmaker

# Deterministic fake addresses for API tests that don't touch a chain.
FAKE_DEPLOYMENT = Deployment(
    chain_id=31337,
    start_block=0,
    addresses={name: "0x" + f"{i + 1:040x}" for i, name in enumerate(CONTRACT_NAMES)},
)
MARKETPLACE = FAKE_DEPLOYMENT.addresses["CitrusMarketplace"].lower()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


@pytest.fixture(scope="session")
def engine(settings: Settings) -> Iterator[Engine]:
    """Fresh schema on the test database, built by the real migrations."""
    eng = create_engine(settings.test_database_url)
    try:
        with eng.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    except Exception as exc:
        pytest.skip(f"test database unavailable ({exc.__class__.__name__}); run `docker compose up -d`")
    alembic_upgrade(settings.test_database_url)
    yield eng
    eng.dispose()


def truncate_all(engine: Engine) -> None:
    names = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    truncate_all(engine)
    session = make_sessionmaker(engine)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(engine: Engine, db: Session) -> Iterator[TestClient]:
    app = create_app()

    def override_db() -> Iterator[Session]:
        session = make_sessionmaker(engine)()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_deployment] = lambda: FAKE_DEPLOYMENT
    with TestClient(app) as c:
        yield c
