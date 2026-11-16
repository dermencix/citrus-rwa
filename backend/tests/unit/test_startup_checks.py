"""Startup check (M2 review): a stale ABI, an unhandled event or a bad deployments file is reported
or stops the indexer instead of silently dropping data."""

import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.api.deps import get_deployment
from citrus.chain.registry import ABI_DIR, CONTRACT_NAMES, DeploymentError
from citrus.config import Settings, get_settings
from citrus.db.models import ChainEvent, IndexerState
from citrus.indexer.checks import Problem, abi_problems
from citrus.indexer.handlers import IGNORED_EVENTS, UnhandledEvent
from citrus.indexer.projector import project

ADDRESSES = {name: "0x" + f"{i + 1:040x}" for i, name in enumerate(CONTRACT_NAMES)}


@pytest.fixture
def abi_dir(tmp_path: Path) -> Path:
    target = tmp_path / "abis"
    shutil.copytree(ABI_DIR, target)
    return target


def _edit_abi(abi_dir: Path, name: str, edit: object) -> None:
    path = abi_dir / f"{name}.json"
    abi = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(edit(abi)), encoding="utf-8")  # type: ignore[operator]


def messages(problems: list[Problem]) -> str:
    return "\n".join(p.message for p in problems)


def test_repository_abis_handlers_and_build_agree() -> None:
    assert abi_problems(get_settings().contracts_out_dir) == []


def test_every_abi_event_is_handled_or_ignored_on_purpose() -> None:
    assert all(reason for reason in IGNORED_EVENTS.values())
    assert abi_problems(None) == []


def test_event_handled_but_missing_from_abi(abi_dir: Path) -> None:
    _edit_abi(abi_dir, "MockSIM", lambda abi: [i for i in abi if i.get("name") != "Transfer"])
    assert "MockSIM.Transfer has a handler but is not in the ABI" in messages(abi_problems(None, abi_dir))


def test_new_event_without_handler(abi_dir: Path) -> None:
    new = {"type": "event", "name": "Pruned", "anonymous": False, "inputs": []}
    _edit_abi(abi_dir, "CitrusTreeNFT", lambda abi: [*abi, new])
    assert "CitrusTreeNFT.Pruned has no handler" in messages(abi_problems(None, abi_dir))


def test_abi_differs_from_build(abi_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "out" / "SimClock.sol"
    out.mkdir(parents=True)
    out.joinpath("SimClock.json").write_text(json.dumps({"abi": []}), encoding="utf-8")
    problems = abi_problems(tmp_path / "out", abi_dir)
    assert "ABI of SimClock differs from the contract build" in messages(problems)


def test_missing_abi(abi_dir: Path) -> None:
    (abi_dir / "HalBuyer.json").unlink()
    assert "ABI of HalBuyer is missing" in messages(abi_problems(None, abi_dir))


@pytest.mark.parametrize(
    ("content", "error"),
    [
        (None, "no deployments file"),
        ("{not json", "invalid deployments file"),
        (json.dumps({"chainId": 31337}), "lacks SimClock"),
        (json.dumps({**ADDRESSES}), "lacks chainId"),
        (json.dumps({"chainId": 31337, **ADDRESSES, "SimClock": "0x12"}), "invalid deployments file"),
    ],
)
def test_bad_deployments_file_is_a_clear_error(tmp_path: Path, content: str | None, error: str) -> None:
    path = tmp_path / "31337.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    settings = Settings(deployments_file=path)
    with pytest.raises(HTTPException) as exc:
        get_deployment(settings)
    assert exc.value.status_code == 503 and error in str(exc.value.detail)
    with pytest.raises(DeploymentError, match=error):
        from citrus.chain.registry import Deployment

        Deployment.from_file(path)


def test_api_rereads_a_rewritten_deployments_file(tmp_path: Path) -> None:
    """dev-reset rewrites the file with new addresses; the API used to keep the old ones."""
    path = tmp_path / "31337.json"
    settings = Settings(deployments_file=path)
    path.write_text(json.dumps({"chainId": 31337, **ADDRESSES}), encoding="utf-8")
    first = get_deployment(settings)
    moved = {**ADDRESSES, "CitrusMarketplace": "0x" + "ab" * 20}
    path.write_text(json.dumps({"chainId": 31337, **moved}), encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    second = get_deployment(settings)
    assert first.addresses["CitrusMarketplace"] != second.addresses["CitrusMarketplace"]
    assert second.addresses["CitrusMarketplace"].lower() == "0x" + "ab" * 20


def _event(contract: str, name: str, log_index: int) -> ChainEvent:
    return ChainEvent(
        chain_id=31337,
        block_number=1,
        block_hash="0x" + "11" * 32,
        tx_hash="0x" + "22" * 32,
        tx_from="0x" + "33" * 20,
        log_index=log_index,
        contract=contract,
        address=ADDRESSES[contract].lower(),
        event_name=name,
        args={},
    )


def test_projector_stops_on_an_unhandled_event(db: Session) -> None:
    db.add(IndexerState(chain_id=31337, last_ingested_block=1))
    db.add(_event("CitrusMarketplace", "FeeSet", 0))  # ignored on purpose: passes
    db.add(_event("CitrusTreeNFT", "Pruned", 1))  # nobody handles it
    db.flush()
    with pytest.raises(UnhandledEvent, match=r"CitrusTreeNFT\.Pruned at block 1"):
        project(db, 31337)


def test_health_reports_problems_but_stays_up(client: TestClient, tmp_path: Path) -> None:
    app = client.app
    app.dependency_overrides[get_settings] = lambda: Settings(  # type: ignore[attr-defined]
        deployments_file=tmp_path / "missing.json", rpc_url="http://127.0.0.1:9"
    )
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert any("no deployments file" in p["message"] and p["fatal"] for p in body["problems"])
