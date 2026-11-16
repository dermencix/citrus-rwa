"""Startup check against a real chain, and the ingest stopping on an event its ABIs cannot decode
(M2 review: such logs used to be skipped, and lost once the cursor moved on)."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, func, select
from web3 import Web3

from citrus.api.chain_state import read_chain_state
from citrus.chain.registry import Deployment, Registry, hex0x
from citrus.config import Settings
from citrus.db.models import ChainEvent, IndexerState
from citrus.db.session import session_scope
from citrus.indexer.checks import chain_problems, startup_problems
from citrus.indexer.ingest import UnknownEvent, rollback_to
from citrus.indexer.service import index_once
from tests.conftest import truncate_all
from tests.integration.anvil import LocalChain, local_chain

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def chain(engine: Engine, settings: Settings) -> Iterator[LocalChain]:
    with local_chain(8557, settings, seed=True) as lc:
        yield lc


def test_matching_deployment_has_no_problems(chain: LocalChain) -> None:
    assert startup_problems(chain.registry, chain.settings) == []


def test_wrong_chain_id_in_settings(chain: LocalChain) -> None:
    settings = chain.settings.model_copy(update={"chain_id": 1})
    assert any("CITRUS_CHAIN_ID is 1" in p.message for p in chain_problems(chain.registry, settings))


def test_addresses_without_code(chain: LocalChain) -> None:
    """A deployments file left over from another chain: addresses with no contract behind them."""
    deployment = chain.registry.deployment
    stale = Deployment(
        chain_id=deployment.chain_id,
        start_block=0,
        addresses={**deployment.addresses, "HalBuyer": Web3.to_checksum_address("0x" + "de" * 20)},
    )
    problems = chain_problems(Registry(chain.registry.w3, stale), chain.settings)
    assert [p.message.split(" at ")[0] for p in problems] == ["no contract code for HalBuyer"]
    assert all(p.fatal for p in problems)


def test_unknown_event_stops_the_ingest(chain: LocalChain, engine: Engine) -> None:
    truncate_all(engine)
    registry = Registry(chain.registry.w3, chain.registry.deployment)
    # A stale ABI: MockSIM's Transfer is unknown to this registry.
    known = registry._events  # pyright: ignore[reportPrivateUsage]
    registry._events = {  # pyright: ignore[reportPrivateUsage]
        key: (contract, abi)
        for key, (contract, abi) in known.items()
        if (contract, abi["name"]) != ("MockSIM", "Transfer")
    }
    with pytest.raises(UnknownEvent, match="sync-abis"):
        index_once(engine, registry, chain.settings)
    with session_scope(engine) as s:
        assert s.scalar(select(func.count()).select_from(ChainEvent)) == 0
        state = s.get(IndexerState, chain.registry.deployment.chain_id)
        assert state is None or state.last_ingested_block is None

    # With the right ABIs the same blocks index normally.
    assert index_once(engine, chain.registry, chain.settings).ingest.inserted > 0


def test_deployment_identity_follows_the_chain(chain: LocalChain, engine: Engine) -> None:
    """The start block's hash names the deployment: recorded on ingest, filled in for a database
    indexed before the column existed, cleared and taken again when the chain is replaced."""
    truncate_all(engine)
    registry, settings = chain.registry, chain.settings
    chain_id, start = registry.deployment.chain_id, registry.deployment.start_block
    expected = hex0x(registry.w3.eth.get_block(start)["hash"])  # type: ignore[arg-type]

    def stored() -> str | None:
        with session_scope(engine) as s:
            state = s.get(IndexerState, chain_id)
            return state.start_block_hash if state else None

    index_once(engine, registry, settings)
    assert stored() == expected
    with session_scope(engine) as s:
        assert read_chain_state(s, chain_id).deployment_id == f"{chain_id}:{expected}"

    with session_scope(engine) as s:  # indexed before the column existed
        state = s.get(IndexerState, chain_id)
        assert state is not None
        state.start_block_hash = None
    index_once(engine, registry, settings)
    assert stored() == expected

    with session_scope(engine) as s:  # a reorg below the start block: another chain
        state = s.get(IndexerState, chain_id)
        assert state is not None
        rollback_to(s, registry, state, start - 1)
        assert state.start_block_hash is None
    index_once(engine, registry, settings)
    assert stored() == expected
