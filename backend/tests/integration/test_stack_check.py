"""`citrus stack-check`: the whole M2 check on a throwaway stack, and nothing left behind."""

import pytest
from sqlalchemy import create_engine, make_url, text

from citrus.config import Settings
from citrus.devtools import stack_check
from citrus.devtools.anvil import CONTRACTS_DIR, foundry_bin
from citrus.indexer.verify import Difference, VerifyReport

pytestmark = pytest.mark.integration


def _check_databases(settings: Settings) -> set[str]:
    admin = create_engine(make_url(settings.database_url).set(database="postgres"))
    try:
        with admin.connect() as conn:
            rows = conn.execute(text("SELECT datname FROM pg_database WHERE datname LIKE 'citrus_check_%'"))
            return {r[0] for r in rows}
    finally:
        admin.dispose()


@pytest.fixture
def stack_settings(settings: Settings) -> Settings:
    if foundry_bin("anvil") is None or foundry_bin("forge") is None:
        pytest.skip("Foundry (anvil, forge) not found")
    try:
        _check_databases(settings)
    except Exception as exc:
        pytest.skip(f"Postgres unavailable ({exc.__class__.__name__})")
    return settings


def _leftovers(settings: Settings, before: set[str], files_before: set[str]) -> tuple[set[str], set[str]]:
    files = {p.name for p in (CONTRACTS_DIR / "deployments").glob("test-*.json")}
    return _check_databases(settings) - before, files - files_before


def test_stack_check_passes_and_cleans_up(stack_settings: Settings) -> None:
    before = _check_databases(stack_settings)
    files = {p.name for p in (CONTRACTS_DIR / "deployments").glob("test-*.json")}
    lines: list[str] = []
    steps = stack_check.run_stack_check(stack_settings, log=lines.append)
    assert [s.name for s in steps] == [
        "foundry",
        "temporary database",
        "migrations",
        "chain + deploy",
        "M1 lifecycle",
        "spot fills",
        "startup checks",
        "index",
        "index again",
        "verify",
        "reports",
        "rebuild",
        "verify after rebuild",
        "cleanup",
    ]
    assert all(s.ok for s in steps), lines
    assert lines == [s.line() for s in steps]
    assert _leftovers(stack_settings, before, files) == (set(), set())


def test_a_failing_step_stops_the_run_and_still_cleans_up(
    stack_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A difference fails `verify` with the diagnosis in the step; later steps do not run, and the
    database and Anvil are gone afterwards."""

    def broken(s: object, registry: object) -> VerifyReport:
        report = VerifyReport(chain_id=31337, status="differences", block=1, block_hash="0x01")
        report.differences.append(
            Difference("capacity", "season 1 day 5 planned", {"planned": (9, 0)}, None, None)
        )
        return report

    monkeypatch.setattr("citrus.indexer.verify.verify_report", broken)
    before = _check_databases(stack_settings)
    files = {p.name for p in (CONTRACTS_DIR / "deployments").glob("test-*.json")}
    steps = stack_check.run_stack_check(stack_settings, log=lambda _: None)
    assert [s.name for s in steps][-2:] == ["verify", "cleanup"]
    failed = steps[-2]
    assert not failed.ok and "[capacity] season 1 day 5 planned: planned db=9 chain=0" in failed.detail
    assert steps[-1].ok
    assert _leftovers(stack_settings, before, files) == (set(), set())
