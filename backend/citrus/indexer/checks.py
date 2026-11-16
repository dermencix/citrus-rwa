"""Startup check of deployment, ABIs and handlers (M2 review).

Before indexing, a wrong deployments file, stale ABIs or an event nobody handles would otherwise
show up as silently missing data. The indexer CLI stops on any fatal problem; the API logs the
problems at startup and reports them in `/health`.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from citrus.chain.registry import ABI_DIR, CONTRACT_NAMES, Deployment, DeploymentError, Registry, make_web3
from citrus.config import Settings
from citrus.indexer.handlers import HANDLERS, IGNORED_EVENTS


@dataclass(frozen=True)
class Problem:
    message: str
    fatal: bool = True  # False: worth showing, but indexing may still proceed (e.g. node offline)


def _events(abi: list[dict[str, Any]]) -> set[str]:
    return {item["name"] for item in abi if item["type"] == "event"}


def abi_problems(contracts_out_dir: Path | None = None, abi_dir: Path = ABI_DIR) -> list[Problem]:
    """ABIs against handlers, and against the Foundry build when one is present."""
    problems: list[Problem] = []
    events: set[tuple[str, str]] = set()
    for name in CONTRACT_NAMES:
        path = abi_dir / f"{name}.json"
        if not path.exists():
            problems.append(Problem(f"ABI of {name} is missing ({path}); run `citrus sync-abis`"))
            continue
        abi = json.loads(path.read_text(encoding="utf-8"))
        events |= {(name, event) for event in _events(abi)}
        artifact = contracts_out_dir / f"{name}.sol" / f"{name}.json" if contracts_out_dir else None
        if artifact is not None and artifact.exists():
            built = json.loads(artifact.read_text(encoding="utf-8"))["abi"]
            if built != abi:
                problems.append(
                    Problem(f"ABI of {name} differs from the contract build; run `citrus sync-abis`")
                )
    for contract, event in sorted(set(HANDLERS) - events):
        problems.append(Problem(f"{contract}.{event} has a handler but is not in the ABI (stale ABI?)"))
    for contract, event in sorted(events - set(HANDLERS) - set(IGNORED_EVENTS)):
        problems.append(Problem(f"{contract}.{event} has no handler and is not in IGNORED_EVENTS"))
    return problems


def chain_problems(registry: Registry, settings: Settings) -> list[Problem]:
    """The deployments file against the settings and the node."""
    deployment = registry.deployment
    problems: list[Problem] = []
    if deployment.chain_id != settings.chain_id:
        problems.append(
            Problem(
                f"deployments file is for chain {deployment.chain_id} but CITRUS_CHAIN_ID is "
                f"{settings.chain_id} ({settings.deployments_file})"
            )
        )
    try:
        node_chain = registry.w3.eth.chain_id
    except Exception as exc:  # node down: report it, the follower retries anyway
        reason = exc.__class__.__name__
        problems.append(Problem(f"node at {settings.rpc_url} is unreachable ({reason})", fatal=False))
        return problems
    if node_chain != deployment.chain_id:
        message = f"node at {settings.rpc_url} is chain {node_chain}, deployments file {deployment.chain_id}"
        problems.append(Problem(message))
        return problems
    for name, address in deployment.addresses.items():
        if not registry.w3.eth.get_code(address):  # type: ignore[arg-type]
            problems.append(
                Problem(
                    f"no contract code for {name} at {address}: the deployments file does not match "
                    "this chain (redeploy, or run scripts/dev-reset.ps1)"
                )
            )
    return problems


def startup_problems(registry: Registry, settings: Settings) -> list[Problem]:
    return abi_problems(settings.contracts_out_dir) + chain_problems(registry, settings)


def service_problems(settings: Settings, *, rpc_timeout: float = 3) -> list[Problem]:
    """The same check for the API, which must keep serving reads whatever it finds."""
    try:
        deployment = Deployment.from_file(settings.deployments_file)
    except DeploymentError as exc:
        return [*abi_problems(settings.contracts_out_dir), Problem(str(exc))]
    registry = Registry(make_web3(settings.rpc_url, timeout=rpc_timeout), deployment)
    return startup_problems(registry, settings)
