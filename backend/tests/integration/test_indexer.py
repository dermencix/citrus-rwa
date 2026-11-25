"""End-to-end: a real Anvil node, the Foundry deploy + lifecycle scripts, then the indexer.

This is M2's definition of done: projections match the chain, re-indexing changes nothing, and a
reorg is rolled back cleanly.
"""

import json
import threading
import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session
from web3 import Web3
from web3.exceptions import ContractCustomError

from citrus.api import views
from citrus.api.app import create_app
from citrus.api.deps import get_db, get_deployment, request_session
from citrus.chain.registry import Registry
from citrus.config import Settings, get_settings
from citrus.db.models import (
    ChainEvent,
    Claimable,
    HarvestReport,
    IndexerState,
    Listing,
    Lot,
    LotBalance,
    OperatorApproval,
    ProducerAgreement,
    RoleAssignment,
    Season,
    SeasonDayCapacity,
    SimBalance,
    SimClockState,
    TreeOwnership,
    TreeSeason,
)
from citrus.db.session import make_sessionmaker, session_scope
from citrus.devtools.stack_check import projection_snapshot
from citrus.domain import reports
from citrus.indexer import ingest as ingest_module
from citrus.indexer import service
from citrus.indexer.projector import project, reset_projections
from citrus.indexer.service import index_once, indexer_lock, rebuild
from citrus.indexer.verify import format_text, verify, verify_report
from citrus.metadata import store as metadata_store
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain

pytestmark = pytest.mark.integration

PORT = 8546

ADMIN = "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266"
AUDITOR = "0x3c44cdddb6a900fa2b585dd299e03d12fa4293bc"
PRODUCER = "0x70997970c51812dc3a010c7d01b50e0d17dc79c8"
TREASURY = "0x90f79bf6eb2c4f870365e785982e1f101e93b906"
AYSE = "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65"
MEHMET = "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc"
BUYER = "0x976ea74026e726554db657fa54763abd0c3a0aa9"
SIM = 10**18


@pytest.fixture(scope="module")
def chain(engine: Engine, settings: Settings) -> Iterator[tuple[Registry, Settings]]:
    with local_chain(PORT, settings) as lc:
        lc.forge_script("script/PlayLifecycle.s.sol")
        truncate_all(engine)
        yield lc.registry, lc.settings


def test_projections_match_chain_after_lifecycle(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    run = index_once(engine, registry, settings)
    assert run.ingest.inserted > 0
    assert run.projected == run.ingest.inserted

    with session_scope(engine) as s:
        assert verify(s, registry) == []

        # Same numbers as contracts/test/Lifecycle.t.sol
        lot = s.scalars(select(Lot)).one()
        assert (lot.approved_grams, lot.claimed_grams, lot.total_supply) == (73_470, 73_470, 73_470)
        balances = {b.account: b.balance for b in s.scalars(select(LotBalance))}
        assert balances == {AYSE: 21_429, PRODUCER: 22_041, BUYER: 30_000}
        sim = {b.account: int(b.balance) for b in s.scalars(select(SimBalance))}
        assert sim[TREASURY] == 12 * SIM + 75 * SIM // 10
        assert sim[PRODUCER] == 1_188 * SIM
        season = s.scalars(select(Season)).one()
        assert (season.state, season.tree_count, season.approved) == ("Finalized", 1, 1)
        assert s.scalars(select(TreeSeason)).one().beneficiary == AYSE

        # The indexer published the lot's metadata document (trees are published by seed).
        doc = metadata_store.document(s, metadata_store.LOT, lot.lot_id)
        assert doc is not None and doc.version == 1
        assert doc.document["properties"]["expiry_day"] == lot.expiry_day


def _api(engine: Engine, registry: Registry, settings: Settings) -> TestClient:
    app = create_app()

    def db() -> Iterator[Session]:
        yield from request_session(engine)

    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_deployment] = lambda: registry.deployment
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_tree_and_lot_history(chain: tuple[Registry, Settings], engine: Engine) -> None:
    """Who held the tree, when the season right was fixed, which report became which lot, where it
    was claimed: every step with its transaction, block and linked objects."""
    registry, settings = chain
    index_once(engine, registry, settings)
    client = _api(engine, registry, settings)

    tree = client.get("/trees/1/history").json()
    events = [e["event"] for e in tree]
    for expected in [
        "TreeMinted",
        "Listed",
        "Purchased",
        "Transfer",
        "BeneficiaryRecorded",
        "ReportApproved",
    ]:
        assert expected in events, expected
    assert events.index("Listed") < events.index("Purchased") < events.index("BeneficiaryRecorded")
    assert events.count("TreeMinted") == 1 and all(e["links"]["tree_id"] in (1, None) for e in tree)
    transfer = next(e for e in tree if e["event"] == "Transfer")
    assert (transfer["args"]["from"], transfer["args"]["to"]) == (PRODUCER, AYSE)
    right = next(e for e in tree if e["event"] == "BeneficiaryRecorded")
    assert right["args"]["beneficiary"] == AYSE and right["links"]["season_id"] == 1
    approved = next(e for e in tree if e["event"] == "ReportApproved")
    assert approved["links"]["lot_id"] == 1 and approved["links"]["report_id"] == 1
    days = [e["day"] for e in tree]
    assert days == sorted(days) and days[-1] > 0

    with session_scope(engine) as s:
        for e in tree:  # each entry is the stored event, with its real transaction
            row = s.scalars(
                select(ChainEvent).where(
                    ChainEvent.block_number == e["block_number"], ChainEvent.log_index == e["log_index"]
                )
            ).one()
            assert (row.tx_hash, row.event_name) == (e["tx_hash"], e["event"])

    lot = client.get("/lots/1/history").json()
    events = [e["event"] for e in lot]
    for expected in [
        "ReportSubmitted",
        "ReportApproved",
        "LotCreated",
        "Claimed",
        "TransferSingle",
        "Purchased",
    ]:
        assert expected in events, expected
    claims = {e["args"]["account"]: int(e["args"]["grams"]) for e in lot if e["event"] == "Claimed"}
    assert claims == {AYSE: 51_429, PRODUCER: 22_041}
    submitted = next(e for e in lot if e["event"] == "ReportSubmitted")
    assert submitted["links"]["tree_id"] == 1

    # Keyset pages: the same entries, in order, whatever the page size.
    pages, after = [], None
    while True:
        response = client.get("/trees/1/history", params={"limit": 2, **({"after": after} if after else {})})
        pages += response.json()
        after = response.headers.get("X-Next-Cursor")
        if after is None:
            break
    assert pages == tree
    assert client.get("/trees/999/history").status_code == 404
    assert client.get("/lots/999/history").status_code == 404


def test_reindexing_and_rebuild_change_nothing(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    index_once(engine, registry, settings)
    before = projection_snapshot(engine)

    again = index_once(engine, registry, settings)
    assert (again.ingest.inserted, again.projected) == (0, 0)
    assert projection_snapshot(engine) == before

    rebuild(engine, registry)
    assert projection_snapshot(engine) == before


def test_hal_sale_and_waste_keep_reports_consistent(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    hal, sim, harvest = (registry.contract(n) for n in ("HalBuyer", "MockSIM", "CitrusHarvestToken"))
    cs = Web3.to_checksum_address
    hal.functions.configureProduct(1, 1, 25 * 10**15, 100_000, 4_000).transact({"from": cs(ADMIN)})
    sim.functions.mint(hal.address, 5_000 * SIM, "hal budget").transact({"from": cs(ADMIN)})
    harvest.functions.setApprovalForAll(hal.address, True).transact({"from": cs(AYSE)})
    hal.functions.sellToHal(1, 10_000, 0).transact({"from": cs(AYSE)})
    # Waste: the buyer throws away 1 kg (a burn that is not a Hal purchase).
    harvest.functions.burn(cs(BUYER), 1, 1_000).transact({"from": cs(BUYER)})

    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        lot = s.get(Lot, 1)
        assert lot is not None
        assert (lot.consumed_grams, lot.burned_grams - lot.consumed_grams) == (10_000, 1_000)

        stock = reports.stock(s)
        assert all(c.ok for c in stock.checks), stock.checks
        assert (stock.total.consumed, stock.total.wasted, stock.total.circulating) == (10_000, 1_000, 62_470)

        money = reports.money_supply(s, hal.address.lower())
        assert all(c.ok for c in money.checks), money.checks
        assert money.minted_by_reason["hal budget"] == 5_000 * SIM
        assert money.held_by_group["hal"] == 5_000 * SIM - 245 * SIM  # 10 kg at 25 SIM/kg minus slope


def test_zero_value_moves_do_not_stop_the_indexer(chain: tuple[Registry, Settings], engine: Engine) -> None:
    """ERC-1155 allows zero-value burns and transfers, also of lots that were never created; anyone can
    send one. They stay in chain_events but must not halt the projector or touch balances."""
    registry, settings = chain
    harvest = registry.contract("CitrusHarvestToken")
    cs = Web3.to_checksum_address
    index_once(engine, registry, settings)
    before = projection_snapshot(engine)
    harvest.functions.burn(cs(AYSE), 999, 0).transact({"from": cs(AYSE)})
    harvest.functions.burn(cs(AYSE), 1, 0).transact({"from": cs(AYSE)})
    harvest.functions.safeTransferFrom(cs(AYSE), cs(MEHMET), 1, 0, b"").transact({"from": cs(AYSE)})

    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        assert s.get(Lot, 999) is None
        assert s.scalars(select(LotBalance).where(LotBalance.lot_id == 999)).first() is None
    after = projection_snapshot(engine)
    assert after["lots"] == before["lots"] and after["lot_balances"] == before["lot_balances"]


def test_open_season_config_update_is_projected(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    seasons = registry.contract("CitrusSeasonManager")
    cs = Web3.to_checksum_address
    agreement = (1, 7_000, 0)
    cfg = [1, 2027, 7, cs(PRODUCER), 455, 485, 445, 2, 30, 1, agreement]
    seasons.functions.openSeason(cfg).transact({"from": cs(ADMIN)})
    season_id = seasons.functions.seasonIdOf(1, 2027).call()
    cfg[4:8] = [460, 500, 450, 3]
    cfg[10] = (1, 6_000, 0)
    seasons.functions.updateSeasonConfig(season_id, cfg).transact({"from": cs(ADMIN)})

    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        season = s.get(Season, season_id)
        assert season is not None
        assert (season.window_start_day, season.window_end_day, season.plan_deadline_day) == (460, 500, 450)
        assert season.daily_capacity == 3 and season.state == "Open"
        terms = s.get(ProducerAgreement, season_id)
        assert terms is not None and terms.beneficiary_share_bps == 6_000


def test_dead_listings_stay_dead(chain: tuple[Registry, Settings], engine: Engine) -> None:
    """ADR-0010: a tree listing ends at the tree's first transfer, even if the tree comes back; an
    epoch increment ends every older listing of the seller. The API and verify agree with the chain."""
    registry, settings = chain
    market, trees = registry.contract("CitrusMarketplace"), registry.contract("CitrusTreeNFT")
    cs = Web3.to_checksum_address
    owner = trees.functions.ownerOf(1).call()
    other = cs(AYSE) if owner.lower() != AYSE else cs(MEHMET)
    trees.functions.setApprovalForAll(market.address, True).transact({"from": owner})
    market.functions.list(0, 1, 1, 100 * SIM, 2**32 - 1).transact({"from": owner})
    tree_listing = market.functions.listingCount().call()
    trees.functions.transferFrom(owner, other, 1).transact({"from": owner})
    trees.functions.transferFrom(other, owner, 1).transact({"from": other})
    market.functions.list(0, 1, 1, 100 * SIM, 2**32 - 1).transact({"from": owner})
    fresh = market.functions.listingCount().call()
    with pytest.raises(ContractCustomError):
        market.functions.buy(tree_listing, 1, 100 * SIM, 0).call({"from": cs(BUYER)})

    index_once(engine, registry, settings)
    marketplace = market.address.lower()
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        today = s.get(SimClockState, 1).today  # type: ignore[union-attr]
        dead = views.listing_out(s, s.get(Listing, tree_listing), marketplace, today)  # type: ignore[arg-type]
        alive = views.listing_out(s, s.get(Listing, fresh), marketplace, today)  # type: ignore[arg-type]
        assert (dead.active, dead.alive, dead.fillable_amount) == (True, False, 0)
        assert (alive.alive, alive.fillable_amount, alive.valid_until_day) == (True, 1, None)
        # Season rights a buyer gets: the 2026 season is over, the 2027 one (opened above) is still Open.
        assert alive.rights is not None
        assert alive.rights.snapshot_count == trees.functions.snapshotCount(1).call() == 1
        r = alive.rights
        assert (r.included, r.kept_by_seller, r.frozen) == (["2027/28"], [], False)
        assert s.get(TreeOwnership, 1).transfer_count == 2 + int(owner.lower() != PRODUCER)  # type: ignore[union-attr]

    market.functions.incrementEpoch().transact({"from": owner})
    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        today = s.get(SimClockState, 1).today  # type: ignore[union-attr]
        after = views.listing_out(s, s.get(Listing, fresh), marketplace, today)  # type: ignore[arg-type]
        assert (after.alive, after.fillable_amount) == (False, 0)


def test_batch_planning_and_claims_project_like_single_calls(
    chain: tuple[Registry, Settings], engine: Engine
) -> None:
    """ADR-0011 on the 2027 season opened above: a beneficiary plans and swaps several trees in one
    transaction, the producer sets the rest in one, and claimBatch takes two lots at once. Many
    events in one transaction must project like single calls, and a rebuild must change nothing."""
    registry, settings = chain
    names = ("CitrusSeasonManager", "CitrusTreeNFT", "SimClock")
    seasons, trees, clock = (registry.contract(n) for n in names)
    cs = Web3.to_checksum_address
    season_id = seasons.functions.seasonIdOf(1, 2027).call()
    trees.functions.mint(cs(AYSE), 2, 1).transact({"from": cs(ADMIN)})
    trees.functions.mint(cs(AYSE), 3, 1).transact({"from": cs(ADMIN)})
    seasons.functions.beginSnapshot(season_id).transact({"from": cs(ADMIN)})
    seasons.functions.snapshotBatch(season_id, [1, 2, 3]).transact({"from": cs(ADMIN)})
    seasons.functions.finalizeSnapshot(season_id).transact({"from": cs(ADMIN)})

    seasons.functions.chooseHarvestDays(season_id, [2, 3], [461, 462]).transact({"from": cs(AYSE)})
    seasons.functions.chooseHarvestDays(season_id, [2, 3], [462, 461]).transact({"from": cs(AYSE)})  # swap
    clock.functions.advanceTo(451).transact({"from": cs(ADMIN)})
    seasons.functions.producerSetHarvestDays(season_id, [1], [470]).transact({"from": cs(PRODUCER)})
    seasons.functions.startHarvest(season_id).transact({"from": cs(ADMIN)})
    clock.functions.advanceTo(470).transact({"from": cs(ADMIN)})
    lots = []
    for tree_id in (1, 2, 3):
        report_hash = Web3.keccak(text=f"batch-{tree_id}")
        submit = seasons.functions.submitReport(season_id, tree_id, 40_000, 1, report_hash)
        submit.transact({"from": cs(PRODUCER)})
        report_id = seasons.functions.reportCount().call()
        seasons.functions.approveReport(report_id).transact({"from": cs(AUDITOR)})
        lots.append(seasons.functions.getReport(report_id).call()[8])
    ayse_lots = sorted(set(lots[1:]))  # trees 2 and 3 were harvested in different weeks
    assert len(ayse_lots) == 2
    seasons.functions.claimBatch(ayse_lots, cs(AYSE)).transact({"from": cs(AYSE)})

    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        rows = s.scalars(select(TreeSeason).where(TreeSeason.season_id == season_id))
        days = {t.tree_id: t.harvest_day for t in rows}
        assert days == {1: 470, 2: 462, 3: 461}
    before = projection_snapshot(engine)
    rebuild(engine, registry)
    assert projection_snapshot(engine) == before


def test_service_fees_and_forfeits_are_projected(chain: tuple[Registry, Settings], engine: Engine) -> None:
    """M11.2 (ADR-0013) on a hybrid Valencia season: Ayse pays one tree's fee with an exact allowance,
    a third party pays Mehmet's, Ayse's second tree stays unpaid (its share is forfeited), the producer's
    own tree owes nothing; a zero harvest too. Projections, verify, API and rebuild agree."""
    registry, settings = chain
    names = ("CitrusSeasonManager", "CitrusTreeNFT", "SimClock", "MockSIM")
    seasons, trees, clock, sim = (registry.contract(n) for n in names)
    cs = Web3.to_checksum_address
    fee = 100 * SIM
    d = clock.functions.today().call()
    for tree_id, owner in ((10, AYSE), (11, AYSE), (12, MEHMET), (13, PRODUCER)):
        trees.functions.mint(cs(owner), tree_id, 2).transact({"from": cs(ADMIN)})
    cfg = [2, 2027, 7, cs(PRODUCER), d + 20, d + 40, d + 10, 2, 30, 1, (3, 7_000, fee)]
    seasons.functions.openSeason(cfg).transact({"from": cs(ADMIN)})
    season_id = seasons.functions.seasonIdOf(2, 2027).call()
    seasons.functions.beginSnapshot(season_id).transact({"from": cs(ADMIN)})
    seasons.functions.snapshotBatch(season_id, [10, 11, 12, 13]).transact({"from": cs(ADMIN)})
    seasons.functions.finalizeSnapshot(season_id).transact({"from": cs(ADMIN)})

    sim.functions.approve(seasons.address, fee).transact({"from": cs(AYSE)})  # exactly one fee
    seasons.functions.payServiceFees(season_id, [10]).transact({"from": cs(AYSE)})
    sim.functions.mint(cs(AUDITOR), fee, "test").transact({"from": cs(ADMIN)})  # a third party pays
    sim.functions.approve(seasons.address, 2**256 - 1).transact({"from": cs(AUDITOR)})
    seasons.functions.payServiceFees(season_id, [12]).transact({"from": cs(AUDITOR)})

    seasons.functions.chooseHarvestDays(season_id, [10, 11], [d + 20, d + 20]).transact({"from": cs(AYSE)})
    seasons.functions.chooseHarvestDay(season_id, 12, d + 21).transact({"from": cs(MEHMET)})
    seasons.functions.chooseHarvestDay(season_id, 13, d + 21).transact({"from": cs(PRODUCER)})
    clock.functions.advanceTo(d + 11).transact({"from": cs(ADMIN)})
    seasons.functions.startHarvest(season_id).transact({"from": cs(ADMIN)})
    clock.functions.advanceTo(d + 21).transact({"from": cs(ADMIN)})
    for tree_id, grams in ((10, 50_000), (11, 30_000), (12, 0), (13, 20_000)):
        report_hash = Web3.keccak(text=f"fee-{tree_id}")
        seasons.functions.submitReport(season_id, tree_id, grams, 1, report_hash).transact(
            {"from": cs(PRODUCER)}
        )
        report_id = seasons.functions.reportCount().call()
        seasons.functions.approveReport(report_id).transact({"from": cs(AUDITOR)})

    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        rows = {t.tree_id: t for t in s.scalars(select(TreeSeason).where(TreeSeason.season_id == season_id))}
        assert {t: (int(r.fee_wei), r.fee_payer, r.forfeited_grams) for t, r in rows.items()} == {
            10: (fee, AYSE, None),
            11: (fee, None, 21_000),  # floor(30,000 x 0.7) went to the producer
            12: (fee, AUDITOR, None),
            13: (0, None, None),
        }
        forfeited = s.scalars(select(HarvestReport).where(HarvestReport.tree_id == 11)).one()
        assert (forfeited.beneficiary_grams, forfeited.producer_grams, forfeited.forfeited_grams) == (
            0,
            30_000,
            21_000,
        )
        allowance = sim.functions.allowance(cs(AYSE), seasons.address).call()
        assert allowance == 0
        assert reports.money_supply(s, None).service_fees_paid >= 2 * fee

    client = _api(engine, registry, settings)
    fees = client.get(f"/accounts/{AYSE}/service-fees").json()
    mine = next(f for f in fees if f["season_id"] == season_id)
    assert (mine["due_wei"], mine["paid_wei"], mine["payable"]) == (str(fee), str(fee), False)
    assert [e["event"] for e in client.get("/trees/11/history").json()][-1] == "ShareForfeited"
    assert "ServiceFeePaid" in [e["event"] for e in client.get("/trees/10/history").json()]

    before = projection_snapshot(engine)
    rebuild(engine, registry)
    assert projection_snapshot(engine) == before

    # Fault injection: a lost payment is reported in the season group, then a rebuild repairs it.
    with session_scope(engine) as s:
        ts = s.get(TreeSeason, (season_id, 10))
        assert ts is not None
        ts.fee_payer = None
    with session_scope(engine) as s:
        lines = verify(s, registry)
        assert any("[season]" in line and "tree 10 fee" in line for line in lines), lines
    rebuild(engine, registry)
    with session_scope(engine) as s:
        assert verify(s, registry) == []


def test_reorg_is_rolled_back(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    w3 = registry.w3
    sim = registry.contract("MockSIM")
    index_once(engine, registry, settings)

    snapshot_id = w3.provider.make_request("evm_snapshot", [])["result"]  # type: ignore[arg-type]
    sim.functions.transfer(Web3.to_checksum_address(MEHMET), 100 * SIM).transact(
        {"from": Web3.to_checksum_address(AYSE)}
    )
    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert int(s.get(SimBalance, MEHMET).balance) == 10_100 * SIM  # type: ignore[union-attr]

    # Replace the indexed block with a different one at the same height.
    w3.provider.make_request("evm_revert", [snapshot_id])  # type: ignore[arg-type]
    sim.functions.transfer(Web3.to_checksum_address(BUYER), 5 * SIM).transact(
        {"from": Web3.to_checksum_address(AYSE)}
    )

    run = index_once(engine, registry, settings)
    assert run.ingest.reorged
    with session_scope(engine) as s:
        assert verify(s, registry) == []
        assert int(s.get(SimBalance, MEHMET).balance) == 10_000 * SIM  # type: ignore[union-attr]
        assert int(s.get(SimBalance, BUYER).balance) == 9_255 * SIM  # type: ignore[union-attr]


@pytest.mark.parametrize("hook", ["get_logs", "senders"])
def test_reorg_during_ingest_never_stores_orphaned_events(
    chain: tuple[Registry, Settings], engine: Engine, monkeypatch: pytest.MonkeyPatch, hook: str
) -> None:
    """A block's logs are read, then that block is replaced before the round ends: right after the
    log query (its transaction then vanishes) or after the sender lookup too (the scan itself looks
    complete; only the hash check notices). The old events must never be stored next to the new
    chain's tip hash, which would hide the reorg forever."""
    registry, settings = chain
    w3 = registry.w3
    sim = registry.contract("MockSIM")
    cs = Web3.to_checksum_address
    index_once(engine, registry, settings)

    snapshot_id = w3.provider.make_request("evm_snapshot", [])["result"]  # type: ignore[arg-type]
    orphan = sim.functions.transfer(cs(MEHMET), 7 * SIM).transact({"from": cs(AYSE)})

    # "senders" is the batched sender lookup: it completes on the old block, so only the hash check
    # after the scan can notice the replacement.
    owner, name = (ingest_module, "_senders" if hook == "senders" else "_get_logs")
    real = getattr(owner, name)
    calls = {"n": 0}

    def call_then_reorg(*args, **kwargs):  # type: ignore[no-untyped-def]
        out = real(*args, **kwargs)
        calls["n"] += 1
        if calls["n"] == 1:  # the old block's data is in hand; now the chain replaces that block
            w3.provider.make_request("evm_revert", [snapshot_id])  # type: ignore[arg-type]
            sim.functions.transfer(cs(BUYER), 3 * SIM).transact({"from": cs(AYSE)})
        return out

    monkeypatch.setattr(owner, name, call_then_reorg)
    index_once(engine, registry, settings)
    assert calls["n"] >= 2  # the first scan was dropped and repeated

    with session_scope(engine) as s:
        assert verify(s, registry) == []
        stored = set(s.scalars(select(ChainEvent.tx_hash)))
        assert orphan.to_0x_hex() not in stored
        for account in (AYSE, MEHMET, BUYER):
            chain_balance = sim.functions.balanceOf(cs(account)).call()
            assert int(s.get(SimBalance, account).balance) == chain_balance  # type: ignore[union-attr]

    # A later round finds nothing to fix: the stored tip matches the chain.
    assert not index_once(engine, registry, settings).ingest.reorged


def test_overlapping_projectors_apply_each_event_once(
    chain: tuple[Registry, Settings], engine: Engine
) -> None:
    """Two projector sessions start from the same old cursor. The second must wait for the first and
    then apply nothing: before the row lock it applied every event again (7 wei became 14)."""
    registry, settings = chain
    chain_id = registry.deployment.chain_id
    index_once(engine, registry, settings)
    single = projection_snapshot(engine)
    with session_scope(engine) as s:
        reset_projections(s, chain_id)

    first = make_sessionmaker(engine)()
    try:
        assert project(first, chain_id) > 0  # holds the indexer row until it commits
        applied: list[int] = []

        def second() -> None:
            with session_scope(engine) as s:
                applied.append(project(s, chain_id))

        worker = threading.Thread(target=second)
        worker.start()
        worker.join(timeout=1.0)
        assert worker.is_alive(), "the second projector must wait for the first"
        first.commit()
    finally:
        first.close()
    worker.join(timeout=30)
    assert applied == [0]
    assert projection_snapshot(engine) == single


def test_index_and_rebuild_take_turns(chain: tuple[Registry, Settings], engine: Engine) -> None:
    """An `index --follow` round, a one-off `index` and an `index-rebuild` running at the same time
    end exactly where a single worker would: same balances, counters and cursor."""
    registry, settings = chain
    chain_id = registry.deployment.chain_id
    index_once(engine, registry, settings)
    single = projection_snapshot(engine)
    with session_scope(engine) as s:
        reset_projections(s, chain_id)

    with indexer_lock(engine, chain_id):
        workers = [
            threading.Thread(target=index_once, args=(engine, registry, settings)),
            threading.Thread(target=index_once, args=(engine, registry, settings)),
            threading.Thread(target=rebuild, args=(engine, registry)),
        ]
        for w in workers:
            w.start()
        time.sleep(0.5)
        assert all(w.is_alive() for w in workers), "everyone waits while the lock is held"
    for w in workers:
        w.join(timeout=60)
        assert not w.is_alive()
    assert projection_snapshot(engine) == single
    with session_scope(engine) as s:
        assert verify(s, registry) == []


def test_failed_reorg_replay_leaves_the_old_projections_visible(
    chain: tuple[Registry, Settings], engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reorg round whose replay fails must not leave (or ever show) empty projections: the rollback,
    reset and replay commit together, so a failure keeps the last consistent state and the next
    round finds the reorg again and finishes it."""
    registry, settings = chain
    w3 = registry.w3
    sim = registry.contract("MockSIM")
    cs = Web3.to_checksum_address
    snapshot_id = w3.provider.make_request("evm_snapshot", [])["result"]  # type: ignore[arg-type]
    sim.functions.transfer(cs(MEHMET), 11 * SIM).transact({"from": cs(AYSE)})
    index_once(engine, registry, settings)
    before = projection_snapshot(engine)
    with session_scope(engine) as s:
        raw_before = s.scalar(select(func.count()).select_from(ChainEvent))
    w3.provider.make_request("evm_revert", [snapshot_id])  # type: ignore[arg-type]
    sim.functions.transfer(cs(BUYER), 2 * SIM).transact({"from": cs(AYSE)})

    def broken(*_args: object) -> int:
        raise RuntimeError("replay failed")

    monkeypatch.setattr(service, "project", broken)
    with pytest.raises(RuntimeError, match="replay failed"):
        index_once(engine, registry, settings)
    # Another session still sees the last consistent state, and nothing of the round was kept.
    assert projection_snapshot(engine) == before
    assert before["sim_balances"]
    with session_scope(engine) as s:
        assert s.scalar(select(func.count()).select_from(ChainEvent)) == raw_before

    monkeypatch.undo()
    run = index_once(engine, registry, settings)
    assert run.ingest.reorged  # found again, because the stale tip hash was not overwritten
    with session_scope(engine) as s:
        assert verify(s, registry) == []


def _drop_balances(s: Session) -> None:
    for row in s.scalars(select(LotBalance)).all()[:3]:
        s.delete(row)


def _add_planned(s: Session) -> None:
    row = s.scalars(select(SeasonDayCapacity)).first()
    assert row is not None
    row.planned += 9


CORRUPTIONS = {
    "tree ownership row deleted": (lambda s: s.delete(s.scalars(select(TreeOwnership)).first()), "ownership"),
    "three lot balance rows deleted": (_drop_balances, "balance"),
    "every role assignment deleted": (lambda s: s.execute(delete(RoleAssignment)), "authority"),
    "operator approvals deleted": (lambda s: s.execute(delete(OperatorApproval)), "authority"),
    "a day's planned trees +9": (_add_planned, "capacity"),
    "a listing row deleted": (lambda s: s.delete(s.scalars(select(Listing)).first()), "listing"),
    "a report row deleted": (lambda s: s.delete(s.scalars(select(HarvestReport)).first()), "report"),
    "a claimable row lowered": (
        lambda s: setattr(s.scalars(select(Claimable)).first(), "claimable", 1),
        "balance",
    ),
}


@pytest.mark.parametrize("name", list(CORRUPTIONS))
def test_verify_finds_missing_and_wrong_rows(
    chain: tuple[Registry, Settings], engine: Engine, name: str
) -> None:
    """verify must notice rows that should exist but do not, not only rows that differ, and file the
    difference under the right group."""
    registry, settings = chain
    index_once(engine, registry, settings)
    session = make_sessionmaker(engine)()
    try:
        assert verify(session, registry) == []
        corrupt, group = CORRUPTIONS[name]
        corrupt(session)
        session.flush()
        report = verify_report(session, registry)
        assert report.status == "differences", name
        assert group in {d.group for d in report.differences}, (name, report.lines())
        assert report.groups[group].differences > 0
        assert sum(g.differences for g in report.groups.values()) == len(report.differences)
    finally:
        session.rollback()
        session.close()


def test_verify_reports_a_tree_the_chain_does_not_have(
    chain: tuple[Registry, Settings], engine: Engine
) -> None:
    """ownerOf reverts for a tree that was never minted. Chain reads go out in batches and one revert
    fails its whole batch; that batch is read again call by call, so the phantom row is the only
    difference and every real tree in the same batch is still compared."""
    registry, settings = chain
    index_once(engine, registry, settings)
    session = make_sessionmaker(engine)()
    try:
        trees_checked = verify_report(session, registry).groups["ownership"].checked
        session.add(TreeOwnership(tree_id=999_999, crop_id=1, owner=AYSE, updated_block=0))
        session.flush()
        report = verify_report(session, registry)
        assert [(d.subject, d.fields) for d in report.differences] == [
            ("tree 999999", {"exists": (True, False)})
        ]
        assert report.groups["ownership"].checked == trees_checked + 1
    finally:
        session.rollback()
        session.close()


def test_verify_report_points_at_the_row_and_its_last_event(
    chain: tuple[Registry, Settings], engine: Engine
) -> None:
    """A difference names only the differing fields, the projection row (table, key, API path) and the
    newest stored event of that object, so diagnosing needs no table search. JSON and text agree."""
    registry, settings = chain
    index_once(engine, registry, settings)
    session = make_sessionmaker(engine)()
    try:
        clean = verify_report(session, registry)
        assert clean.status == "match" and clean.differences == []
        state = session.get(IndexerState, registry.deployment.chain_id)
        assert state is not None
        assert clean.block == state.last_ingested_block and clean.block_hash == state.last_ingested_hash
        assert clean.deployment_id == f"{registry.deployment.chain_id}:{state.start_block_hash}"
        assert clean.checked > 50 and all(
            clean.groups[g].checked for g in ("ownership", "capacity", "authority")
        )

        tree = session.scalars(select(TreeOwnership).order_by(TreeOwnership.tree_id)).first()
        assert tree is not None
        chain_owner = tree.owner
        tree.owner = BUYER
        day = session.scalars(select(SeasonDayCapacity).where(SeasonDayCapacity.planned > 0)).first()
        assert day is not None
        day.planned += 9
        session.flush()
        report = verify_report(session, registry)
        by_subject = {d.subject: d for d in report.differences}

        owner = by_subject[f"tree {tree.tree_id}"]
        assert owner.group == "ownership"
        assert owner.fields == {"owner": (BUYER, chain_owner)}  # crop and transfer count match
        assert owner.record is not None
        assert (owner.record.table, owner.record.key, owner.record.api) == (
            "tree_ownership",
            {"tree_id": tree.tree_id},
            f"/trees/{tree.tree_id}",
        )
        assert owner.last_event is not None
        assert owner.last_event.contract in ("CitrusTreeNFT", "CitrusSeasonManager", "CitrusMarketplace")
        assert owner.last_event.block_number <= (report.block or 0)

        planned = by_subject[f"season {day.season_id} day {day.day} planned"]
        assert planned.group == "capacity"
        assert planned.fields == {"planned": (day.planned, day.planned - 9)}
        assert planned.record is not None and planned.record.table == "season_day_capacity"
        assert planned.last_event is not None
        assert planned.last_event.event in ("HarvestDayChosen", "HarvestDaySetByProducer")
        assert planned.last_event.tx_hash.startswith("0x")

        data = json.loads(json.dumps(report.to_json()))
        assert data["status"] == "differences"
        assert data["differences_count"] == len(report.differences)
        assert data["checked"] == report.checked == clean.checked
        assert data["groups"]["ownership"]["differences"] >= 1
        entry = next(d for d in data["differences"] if d["subject"] == f"tree {tree.tree_id}")
        assert entry["fields"] == {"owner": {"db": BUYER, "chain": chain_owner}}
        assert entry["last_event"]["tx_hash"] == owner.last_event.tx_hash

        text = format_text(report)
        assert text[0].startswith(f"chain {registry.deployment.chain_id} | deployment ")
        assert owner.line() in text
        assert f"    row: tree_ownership(tree_id={tree.tree_id}) | api /trees/{tree.tree_id}" in text
        assert any(line.startswith("DIFF ownership") for line in text)
        assert text[-1] == f"{report.checked} checks, {len(report.differences)} difference(s)"
        assert all(line.isascii() for line in text)
    finally:
        session.rollback()
        session.close()


def test_verify_reads_the_indexed_block_and_waits_for_projection(
    chain: tuple[Registry, Settings], engine: Engine
) -> None:
    """Chain reads are pinned to the last ingested block: a newer, not yet indexed transaction is not
    a mismatch. Stored events that are not projected yet are reported instead of compared."""
    registry, settings = chain
    sim = registry.contract("MockSIM")
    cs = Web3.to_checksum_address
    index_once(engine, registry, settings)
    sim.functions.transfer(cs(MEHMET), 1 * SIM).transact({"from": cs(AYSE)})  # not indexed yet
    with session_scope(engine) as s:
        assert verify(s, registry) == []

    session = make_sessionmaker(engine)()
    try:
        state = session.get(IndexerState, registry.deployment.chain_id)
        assert state is not None
        state.projected_block -= 1  # pretend the last block's events are still waiting
        session.flush()
        diffs = verify(session, registry)
        assert len(diffs) == 1 and "not projected yet" in diffs[0]
        report = verify_report(session, registry)
        assert report.status == "not_comparable" and report.checked == 0
        assert format_text(report)[-1] == f"not comparable: {diffs[0]}"
    finally:
        session.rollback()
        session.close()
    index_once(engine, registry, settings)
    with session_scope(engine) as s:
        assert verify(s, registry) == []
