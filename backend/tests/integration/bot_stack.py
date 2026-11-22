"""A real exchange stack for the bot tests (M7.6): Anvil after PlayLifecycle, the Rust engine, the
API (TestClient) and the operator, on its own port."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from citrus.config import Settings
from citrus.devtools.anvil import free_port
from citrus.exchange.settler import RoundReport as SettleReport
from citrus.indexer.service import index_once
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain
from tests.integration.test_exchange import Stack, engine_binary, settler


class ApiOverTestClient:
    """`requests.Session.request` on top of the API's TestClient (its own cookie jar)."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        kwargs.pop("timeout", None)
        return self.client.request(method, url, **kwargs)


@contextmanager
def exchange_stack(engine: Engine, settings: Settings, port: int) -> Iterator[Stack]:
    binary = engine_binary()
    with local_chain(port, settings) as lc:
        lc.forge_script("script/PlayLifecycle.s.sol")
        truncate_all(engine)
        engine_port = free_port()
        env = {
            **os.environ,
            "CITRUS_ENGINE_BIND": f"127.0.0.1:{engine_port}",
            "CITRUS_ENGINE_DATABASE_URL": settings.test_database_url.replace(
                "postgresql+psycopg://", "postgresql://"
            ),
            "CITRUS_DEPLOYMENTS_FILE": str(lc.settings.deployments_file),
            "CITRUS_CHAIN_ID": "31337",
            "RUST_LOG": "warn",
        }
        s = Stack(lc, f"http://127.0.0.1:{engine_port}", env, binary)
        s.start_engine()
        try:
            yield s
        finally:
            s.stop_engine()


def sync(stack: Stack, engine: Engine) -> SettleReport:
    """Index, one operator round (bridge + settlement), index again."""
    index_once(engine, stack.lc.registry, stack.lc.settings)
    report = settler(stack, engine).run_once()
    index_once(engine, stack.lc.registry, stack.lc.settings)
    return report
