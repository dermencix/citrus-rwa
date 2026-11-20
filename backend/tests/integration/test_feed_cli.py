"""`citrus feed publish` and `citrus feed sync` on a real chain. A manual price over the deviation
limit is refused unless the user explicitly takes the oracle admin path with a reason, which is kept
in the evidence; a report whose Hal sync failed stays on the feed and `feed sync` finishes it."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, select
from typer.testing import CliRunner

from citrus import cli
from citrus.config import Settings
from citrus.db.models import FeedEvidence, HalProduct, PriceFeedReport
from citrus.db.session import session_scope
from citrus.devtools.anvil import LocalChain
from citrus.indexer.service import index_once
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain

pytestmark = pytest.mark.integration


@pytest.fixture
def chain(engine: Engine, settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[LocalChain]:
    truncate_all(engine)
    with local_chain(8564, settings, seed=True) as lc:
        from citrus.db import session
        from citrus.indexer import service

        monkeypatch.setattr(cli, "get_settings", lambda: lc.settings)
        monkeypatch.setattr(service, "make_registry", lambda _settings: lc.registry)
        monkeypatch.setattr(session, "get_engine", lambda url=None: engine)
        yield lc


def publish(*args: str) -> Any:
    return CliRunner().invoke(cli.app, ["feed", "publish", "--crop", "1", "--grade", "2", *args])


def configure_hal(lc: LocalChain) -> None:
    hal = lc.registry.contract("HalBuyer")
    admin = lc.registry.w3.eth.accounts[0]
    tx = hal.functions.configureProduct(1, 2, 10**16, 1_000_000, 9_000).transact({"from": admin})
    lc.registry.w3.eth.wait_for_transaction_receipt(tx)


def hal_reference(engine: Engine, lc: LocalChain) -> tuple[str | None, bool | None]:
    index_once(engine, lc.registry, lc.settings)
    with session_scope(engine) as s:
        p = s.get(HalProduct, (1, 2))
        assert p is not None
        return p.ref_source_hash, p.ref_admin_override


def next_day(lc: LocalChain) -> None:
    clock = lc.registry.contract("SimClock")
    admin = lc.registry.w3.eth.accounts[0]
    tx = clock.functions.advanceTo(clock.functions.today().call() + 1).transact({"from": admin})
    lc.registry.w3.eth.wait_for_transaction_receipt(tx)


def feed_reports(engine: Engine, lc: LocalChain) -> list[PriceFeedReport]:
    index_once(engine, lc.registry, lc.settings)
    with session_scope(engine) as s:
        return list(s.scalars(select(PriceFeedReport).order_by(PriceFeedReport.block_number)))


def test_override_needs_a_reason_before_anything_is_sent() -> None:
    # Checked before the chain is touched: no fixture, no node.
    result = publish("--price-per-kg", "20", "--admin-override")
    assert result.exit_code == 1 and "--admin-override needs --reason" in result.output
    result = publish("--price-per-kg", "20", "--reason", "fix")
    assert result.exit_code == 1 and "--reason only goes with --admin-override" in result.output


def test_a_price_over_the_limit_needs_an_explicit_override(chain: LocalChain, engine: Engine) -> None:
    configure_hal(chain)
    assert hal_reference(engine, chain) == (None, None)  # set by hand
    first = publish("--price-per-kg", "10")
    assert first.exit_code == 0, first.output
    assert "signed by the feeder" in first.output
    signed_hash, admin = hal_reference(engine, chain)
    assert signed_hash is not None and admin is False  # "Feeder imzalı"
    next_day(chain)

    # Doubling the price is over the deviation limit: refused, nothing written.
    refused = publish("--price-per-kg", "20")
    assert refused.exit_code == 1
    assert "over the feed's deviation limit" in refused.output and "nothing was published" in refused.output
    # An override without a reason is refused as well.
    no_reason = publish("--price-per-kg", "20", "--admin-override", "--reason", "  ")
    assert no_reason.exit_code == 1 and "needs --reason" in no_reason.output
    assert len(feed_reports(engine, chain)) == 1
    with session_scope(engine) as s:
        assert len(list(s.scalars(select(FeedEvidence)))) == 1  # no evidence left behind by refusals

    ok = publish("--price-per-kg", "20", "--admin-override", "--reason", "frost cut the supply")
    assert ok.exit_code == 0, ok.output
    assert "written by the oracle admin" in ok.output and "frost cut the supply" in ok.output
    reports = feed_reports(engine, chain)
    assert [r.admin_override for r in reports] == [False, True]
    with session_scope(engine) as s:
        evidence = s.get(FeedEvidence, reports[1].source_hash)
        assert evidence is not None
        assert evidence.payload["admin_override"] == {"reason": "frost cut the supply"}
    # The Hal now follows the admin's report: "Yönetici istisnası".
    assert hal_reference(engine, chain) == (reports[1].source_hash, True)

    # Within the limit an override is not needed and not used.
    next_day(chain)
    within = publish("--price-per-kg", "21", "--admin-override", "--reason", "habit")
    assert within.exit_code == 0, within.output
    assert "override was not needed" in within.output
    assert [r.admin_override for r in feed_reports(engine, chain)] == [False, True, False]
    assert hal_reference(engine, chain)[1] is False
    configure_hal(chain)  # a reference set by hand again: no feed path
    assert hal_reference(engine, chain) == (None, None)


def test_a_failed_sync_leaves_the_price_on_the_feed_and_feed_sync_finishes_it(
    chain: LocalChain, engine: Engine
) -> None:
    # The Hal does not buy crop 1 grade 2 yet: the report goes on chain, the sync reverts.
    result = publish("--price-per-kg", "12.5")
    assert result.exit_code == 1
    assert "published: day 0, crop 1 grade 2 = 12.5 SIM/kg, signed by the feeder; tx 0x" in result.output
    assert "the price is on the feed (day 0), but the Hal was not synced" in result.output
    assert "(ProductNotConfigured)" in result.output
    assert "citrus feed sync --crop 1 --grade 2" in result.output
    [report] = feed_reports(engine, chain)
    assert report.price_per_gram == 125 * 10**14
    # Publishing it again the same day is what the message warns about: the feed refuses it.
    again = publish("--price-per-kg", "12.5")
    assert again.exit_code == 1
    assert "nothing was published" in again.output and "(StaleReport)" in again.output
    assert len(feed_reports(engine, chain)) == 1

    # Once the Hal buys the product (reference set by hand), `feed sync` does only the second step.
    configure_hal(chain)
    synced = CliRunner().invoke(cli.app, ["feed", "sync", "--crop", "1", "--grade", "2"])
    assert synced.exit_code == 0, synced.output
    assert f"reference {125 * 10**14} wei/g = feed price of day 0" in synced.output
    assert hal_reference(engine, chain) == (report.source_hash, False)
    hal = chain.registry.contract("HalBuyer")
    assert hal.functions.product(1, 2).call()[0] == report.price_per_gram
    assert len(feed_reports(engine, chain)) == 1  # no new report


def test_feed_sync_without_a_feed_price_fails_clearly(chain: LocalChain) -> None:
    configure_hal(chain)
    result = CliRunner().invoke(cli.app, ["feed", "sync", "--crop", "1", "--grade", "2"])
    assert result.exit_code == 1
    assert "the Hal was not synced" in result.output and "(FeedNotFresh)" in result.output
