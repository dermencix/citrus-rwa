"""M7.2 on a real chain: orders signed in Python through Anvil's `eth_signTypedData_v4` are the ones
CitrusSpotSettlement hashes and settles; the indexer projects fills, a failed fill, a cancel and an
epoch, and `verify` finds no difference."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, select
from web3 import Web3

from citrus.api.history import lot_filter
from citrus.chain.registry import Registry, send_transaction
from citrus.config import Settings
from citrus.db.models import (
    ChainEvent,
    LotBalance,
    SimBalance,
    SpotEpoch,
    SpotFailedFill,
    SpotOrderState,
    SpotSettlement,
)
from citrus.db.session import session_scope
from citrus.exchange.order import BUY, SELL, Order, order_hash, sign_order
from citrus.indexer.service import index_once
from citrus.indexer.verify import verify
from tests.conftest import truncate_all
from tests.integration.anvil import local_chain

pytestmark = pytest.mark.integration

PORT = 8565
AYSE = "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65"  # account 4, holds lot 1 after PlayLifecycle
MEHMET = "0x9965507d1a55bcc2695c58ba16fb37d819b0a4dc"  # account 5, 10,000 SIM
TREASURY = "0x90f79bf6eb2c4f870365e785982e1f101e93b906"
SIM = 10**18
ASK = 26 * 10**15  # 26 SIM/kg
BID = 265 * 10**14  # 26.5 SIM/kg
GRAMS = 10_000
NO_EXPIRY = 2**32 - 1


@pytest.fixture(scope="module")
def chain(engine: Engine, settings: Settings) -> Iterator[tuple[Registry, Settings]]:
    with local_chain(PORT, settings) as lc:
        lc.forge_script("script/PlayLifecycle.s.sol")
        truncate_all(engine)
        yield lc.registry, lc.settings


def _send(registry: Registry, fn: object, sender: str) -> None:
    _, ok = send_transaction(registry.w3, fn, Web3.to_checksum_address(sender))  # type: ignore[arg-type]
    assert ok


def _order(trader: str, side: int, price: int, salt: int, *, post_only: bool = False) -> Order:
    return Order(trader, side, 1, GRAMS, price, NO_EXPIRY, 0, salt, post_only)


def test_python_signed_orders_settle_and_index(chain: tuple[Registry, Settings], engine: Engine) -> None:
    registry, settings = chain
    w3 = registry.w3
    spot = registry.contract("CitrusSpotSettlement")
    settler = list(w3.eth.accounts)[18]  # the exchange operator (DeployLocal)
    assert spot.functions.hasRole(spot.functions.SETTLER_ROLE().call(), settler).call()

    harvest = registry.contract("CitrusHarvestToken")
    _send(registry, harvest.functions.setApprovalForAll(spot.address, True), AYSE)
    _send(registry, registry.contract("MockSIM").functions.approve(spot.address, 2**256 - 1), MEHMET)

    ask = _order(AYSE, SELL, ASK, 1, post_only=True)
    bid = _order(MEHMET, BUY, BID, 2)
    ask_sig = sign_order(w3, ask, spot.address)
    bid_sig = sign_order(w3, bid, spot.address)
    # The contract's hash is the Python digest.
    for order in (ask, bid):
        on_chain = bytes(spot.functions.hashOrder(order.as_tuple()).call())
        assert on_chain == order_hash(order, 31337, spot.address)

    ask2 = _order(AYSE, SELL, ASK, 4, post_only=True)
    ask2_sig = sign_order(w3, ask2, spot.address)
    forged = _order(MEHMET, BUY, BID, 3)  # carries the signature of another bid
    fills = [
        (ask.as_tuple(), ask_sig, bid.as_tuple(), bid_sig, GRAMS),
        (ask2.as_tuple(), ask2_sig, forged.as_tuple(), bid_sig, GRAMS),
    ]
    _send(registry, spot.functions.settle(fills), settler)
    _send(registry, spot.functions.cancel(_order(AYSE, SELL, ASK, 5).as_tuple()), AYSE)
    _send(registry, spot.functions.incrementEpoch(), MEHMET)

    index_once(engine, registry, settings)
    ask_hash = "0x" + order_hash(ask, 31337, spot.address).hex()
    bid_hash = "0x" + order_hash(bid, 31337, spot.address).hex()
    total = ASK * GRAMS  # at the maker's price
    fee = total // 100  # the buyer is the taker: on top of the payment
    with session_scope(engine) as s:
        assert verify(s, registry) == []

        fill = s.scalars(select(SpotSettlement)).one()
        assert (fill.maker_hash, fill.taker_hash) == (ask_hash, bid_hash)
        assert (fill.buyer, fill.seller) == (MEHMET, AYSE)
        assert (fill.amount, int(fill.price_per_gram), int(fill.fee)) == (GRAMS, ASK, fee)
        states = {r.order_hash: r for r in s.scalars(select(SpotOrderState))}
        assert (states[ask_hash].trader, states[ask_hash].filled) == (AYSE, GRAMS)
        assert (states[bid_hash].trader, states[bid_hash].filled) == (MEHMET, GRAMS)
        assert sum(r.cancelled for r in states.values()) == 1

        failed = s.scalars(select(SpotFailedFill)).one()
        assert failed.error_name == "InvalidSignature"
        assert failed.reason.endswith(order_hash(forged, 31337, spot.address).hex())  # the culprit
        assert [(r.trader, r.epoch) for r in s.scalars(select(SpotEpoch))] == [(MEHMET, 1)]

        balances = {(b.lot_id, b.account): b.balance for b in s.scalars(select(LotBalance))}
        assert balances[(1, MEHMET)] == GRAMS
        sim = {b.account: int(b.balance) for b in s.scalars(select(SimBalance))}
        assert sim[MEHMET] == 10_000 * SIM - total - fee
        assert sim[TREASURY] == 12 * SIM + 75 * SIM // 10 + fee  # lifecycle fees + this one

        # The fill is in the lot's history.
        names = s.scalars(select(ChainEvent.event_name).where(lot_filter(s, 1))).all()
        assert "Settled" in names
