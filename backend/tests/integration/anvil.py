"""A throwaway Anvil node with Citrus deployed, for integration tests."""

import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from citrus.chain.registry import Deployment, Registry, make_web3
from citrus.config import REPO_ROOT, Settings

CONTRACTS_DIR = REPO_ROOT / "contracts"


def foundry_bin(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidate = Path.home() / ".foundry" / "bin" / (name + (".exe" if os.name == "nt" else ""))
    return str(candidate) if candidate.exists() else None


def wait_for_port(port: int, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"anvil did not open port {port}")


@dataclass
class LocalChain:
    registry: Registry
    settings: Settings
    forge: str
    deployments_file: str  # relative to contracts/ (forge fs_permissions)

    def forge_script(self, script: str, **env: str) -> None:
        subprocess.run(
            [self.forge, "script", script, "--rpc-url", self.settings.rpc_url, "--broadcast", "--quiet"],
            cwd=CONTRACTS_DIR,
            env={**os.environ, "DEPLOYMENTS_FILE": self.deployments_file, **env},
            check=True,
            capture_output=True,
        )


@contextmanager
def local_chain(port: int, settings: Settings, *, seed: bool = True) -> Iterator[LocalChain]:
    """Starts Anvil (20 accounts: role accounts + scenario investors) and runs DeployLocal."""
    anvil, forge = foundry_bin("anvil"), foundry_bin("forge")
    if anvil is None or forge is None:
        pytest.skip("Foundry (anvil, forge) not found")
    deployments_file = f"./deployments/test-{port}.json"
    process = subprocess.Popen([anvil, "--port", str(port), "--accounts", "20", "--silent"])
    try:
        wait_for_port(port)
        rpc_url = f"http://127.0.0.1:{port}"
        test_settings = settings.model_copy(
            update={"rpc_url": rpc_url, "deployments_file": CONTRACTS_DIR / deployments_file}
        )
        subprocess.run(
            [forge, "script", "script/DeployLocal.s.sol", "--rpc-url", rpc_url, "--broadcast", "--quiet"],
            cwd=CONTRACTS_DIR,
            env={**os.environ, "DEPLOYMENTS_FILE": deployments_file, "SEED": "true" if seed else "false"},
            check=True,
            capture_output=True,
        )
        registry = Registry(make_web3(rpc_url), Deployment.from_file(test_settings.deployments_file))
        yield LocalChain(registry, test_settings, forge, deployments_file)
    finally:
        process.terminate()
        process.wait(timeout=10)
        (CONTRACTS_DIR / deployments_file).unlink(missing_ok=True)
