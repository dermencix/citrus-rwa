"""A throwaway Anvil node with Citrus deployed (integration tests and `citrus stack-check`)."""

import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from citrus.chain.registry import Deployment, Registry, make_web3
from citrus.config import REPO_ROOT, Settings

CONTRACTS_DIR = REPO_ROOT / "contracts"
ANVIL_CHAIN_ID = 31337


class FoundryMissing(RuntimeError):
    """anvil or forge is neither on PATH nor in ~/.foundry/bin."""


def foundry_bin(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidate = Path.home() / ".foundry" / "bin" / (name + (".exe" if os.name == "nt" else ""))
    return str(candidate) if candidate.exists() else None


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_port(port: int, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"anvil did not open port {port}")


def _forge(forge: str, script: str, rpc_url: str, env: dict[str, str]) -> None:
    result = subprocess.run(
        [forge, "script", script, "--rpc-url", rpc_url, "--broadcast", "--quiet"],
        cwd=CONTRACTS_DIR,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-15:]
        raise RuntimeError(f"forge script {script} failed:\n" + "\n".join(tail))


@dataclass
class LocalChain:
    registry: Registry
    settings: Settings
    forge: str
    deployments_file: str  # relative to contracts/ (forge fs_permissions)
    port: int

    def forge_script(self, script: str, **env: str) -> None:
        _forge(self.forge, script, self.settings.rpc_url, {"DEPLOYMENTS_FILE": self.deployments_file, **env})


@contextmanager
def local_chain(port: int, settings: Settings, *, seed: bool = True) -> Iterator[LocalChain]:
    """Starts Anvil (30 accounts: role accounts, scenario investors and bots) and runs DeployLocal. Stops the
    node and removes its deployments file on exit."""
    anvil, forge = foundry_bin("anvil"), foundry_bin("forge")
    if anvil is None or forge is None:
        raise FoundryMissing("Foundry (anvil, forge) not found on PATH or in ~/.foundry/bin")
    deployments_file = f"./deployments/test-{port}.json"
    process = subprocess.Popen(
        [anvil, "--port", str(port), "--accounts", "30", "--chain-id", str(ANVIL_CHAIN_ID), "--silent"]
    )
    try:
        wait_for_port(port)
        rpc_url = f"http://127.0.0.1:{port}"
        test_settings = settings.model_copy(
            update={"rpc_url": rpc_url, "deployments_file": CONTRACTS_DIR / deployments_file}
        )
        _forge(
            forge,
            "script/DeployLocal.s.sol",
            rpc_url,
            {"DEPLOYMENTS_FILE": deployments_file, "SEED": "true" if seed else "false"},
        )
        registry = Registry(make_web3(rpc_url), Deployment.from_file(test_settings.deployments_file))
        yield LocalChain(registry, test_settings, forge, deployments_file, port)
    finally:
        process.terminate()
        process.wait(timeout=10)
        (CONTRACTS_DIR / deployments_file).unlink(missing_ok=True)
