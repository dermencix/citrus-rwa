"""Integration tests' throwaway chain: `citrus.devtools.anvil`, skipped without Foundry."""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from citrus.config import Settings
from citrus.devtools import anvil
from citrus.devtools.anvil import CONTRACTS_DIR, LocalChain, foundry_bin, wait_for_port

__all__ = ["CONTRACTS_DIR", "LocalChain", "foundry_bin", "local_chain", "wait_for_port"]


@contextmanager
def local_chain(port: int, settings: Settings, *, seed: bool = True) -> Iterator[LocalChain]:
    if foundry_bin("anvil") is None or foundry_bin("forge") is None:
        pytest.skip("Foundry (anvil, forge) not found")
    with anvil.local_chain(port, settings, seed=seed) as lc:
        yield lc
