"""`citrus settle`: the bridge between the chain and the matching engine, and the settlement operator
(M7.4, ADR-0009).

A local actor tool like `citrus feed` and `citrus simulate`: Anvil (31337) only, account 18 holds
`SETTLER_ROLE` and sends from its unlocked account; no key is held. One round:

1. Chain -> engine. The engine learns the chain only from logged commands. The indexed state is
   compared with the engine's (`GET /state`) and the difference is sent: `SetFee` (the projected
   `FeeSet`, so the engine previews fills at the rate the chain charges), `AdvanceDay`,
   `RegisterLot` (lots still valid today), `EpochChanged`, and every `OrderCancelled` after a
   cursor as `CancelOnChain`. The engine refuses repeats, so the commands are idempotent.
2. Engine -> `spot_fills`. New fills are recorded as `matched`.
3. Settlement. Matched fills go out in batches of up to 50. A batch is recorded with the nonce it
   will use, then its transaction is signed by the node and recorded with its hash, and only then
   sent. If the process dies, or the node's answer is lost, the next round finds the transaction by
   its hash (or sends the same bytes again) instead of sending the fills in a new transaction (a
   second `settle` would fail with `Overfill` and wrongly bust them). Only an answer from the node
   that refuses the transaction, and a node that then does not know it, puts the fills back. Each
   fill emits exactly one `Settled` or `FillFailed`, in order, so the receipt's logs map to the
   batch by position. A failed fill is reported to the
   engine as `BustFill` with the order at fault, decoded from the revert reason.
"""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from typing import Any, NoReturn

from eth_abi.abi import decode as abi_decode
from requests import RequestException
from sqlalchemy import Engine, func, select, text, tuple_
from sqlalchemy.exc import OperationalError
from web3 import Web3

from citrus.chain.registry import CONTRACT_NAMES, Registry, RpcError, encode_call, load_abi, raw_int, rpc
from citrus.db.models import (
    ChainEvent,
    EngineLog,
    ExchangeBridgeState,
    IndexerState,
    Lot,
    SimClockState,
    SpotEpoch,
    SpotFee,
    SpotFill,
    SpotSettleBatch,
)
from citrus.db.session import session_scope
from citrus.exchange.engine_client import EngineClient, EngineError, EngineUnavailable
from citrus.exchange.order import BUY, Order

ANVIL_CHAIN_ID = 31337
SETTLER_ANVIL_INDEX = 18  # contracts/script/DeployLocal.s.sol
MAX_FILLS = 50  # CitrusSpotSettlement.MAX_FILLS
# Per-fill gas measured in contracts/snapshots/SpotGas.json is 110-250 k (the first fill of a pair
# of accounts writes cold storage); 50 fills stay far below the 30 M block limit.
GAS_BASE = 150_000
GAS_PER_FILL = 300_000
PRIORITY_FEE_WEI = 10**9  # 1 gwei tip; the fee cap is twice the base fee at signing plus this
FILL_PAGE = 1_000
# Engine refusals that only mean "already done": the bridge may send a command twice.
IDEMPOTENT = {
    "day_not_in_future",
    "lot_exists",
    "lot_already_expired",
    "epoch_not_increasing",
    "already_cancelled_on_chain",
    "fill_already_busted",
    "fee_unchanged",
}
SETTLE_LOCK_NAMESPACE = 0x43_53_54_4C  # "CSTL"

log = logging.getLogger("citrus.settle")


class SettleError(RuntimeError):
    """The operator cannot go on safely (wrong chain, a whole settle reverted, a lost batch)."""


@dataclass
class RoundReport:
    commands: int = 0
    new_fills: int = 0
    batches: int = 0
    settled: int = 0
    busted: int = 0

    def __str__(self) -> str:
        return (
            f"{self.commands} command(s) to the engine, {self.new_fills} new fill(s), "
            f"{self.batches} batch(es): {self.settled} settled, {self.busted} busted"
        )


# ---------------------------------------------------------------------------- revert reasons


@cache
def _errors() -> dict[bytes, tuple[str, list[str]]]:
    """Revert selector -> (error name, input types), from the committed ABIs of every contract."""
    out: dict[bytes, tuple[str, list[str]]] = {}
    for contract in CONTRACT_NAMES:
        for item in load_abi(contract):
            if item.get("type") == "error":
                types = [i["type"] for i in item.get("inputs", [])]
                selector = Web3.keccak(text=f"{item['name']}({','.join(types)})")[:4]
                out.setdefault(bytes(selector), (item["name"], types))
    return out


def decode_reason(reason: str) -> tuple[str | None, list[Any]]:
    """`FillFailed.reason` (0x-hex revert data) -> (error name, arguments); (None, []) if unknown."""
    data = bytes.fromhex(reason.removeprefix("0x"))
    known = _errors().get(data[:4]) if len(data) >= 4 else None
    if known is None:
        return None, []
    name, types = known
    try:
        return name, list(abi_decode(types, data[4:]))
    except Exception:
        return name, []


def culprit_of(
    reason: str, maker_hash: str, taker_hash: str, buyer: str, maker_side: int
) -> tuple[str | None, str]:
    """(error name, culprit) of a failed fill. Errors that name an order (its hash first) blame that
    order; a buyer contract refusing the lot tokens blames the buyer's order; anything else (a lot
    no longer active, an operator mistake, an unknown reason) blames neither."""
    name, args = decode_reason(reason)
    if args and isinstance(args[0], bytes) and len(args[0]) == 32:
        h = "0x" + args[0].hex()
        if h == maker_hash.lower():
            return name, "maker"
        if h == taker_hash.lower():
            return name, "taker"
    if name == "ERC1155InvalidReceiver" and args and str(args[0]).lower() == buyer.lower():
        return name, "maker" if maker_side == BUY else "taker"
    return name, "none"


def _engine_order(o: dict[str, Any]) -> tuple[Order, bytes]:
    m = o["order"]
    order = Order(
        trader=Web3.to_checksum_address(m["trader"]),
        side=int(m["side"]),
        lot_id=int(m["lotId"]),
        amount=int(m["amount"]),
        price_per_gram=int(m["pricePerGram"]),
        valid_until_day=int(m["validUntilDay"]),
        epoch=int(m["epoch"]),
        salt=int(m["salt"]),
        post_only=bool(m["postOnly"]),
    )
    return order, bytes.fromhex(o["signature"].removeprefix("0x"))


# ---------------------------------------------------------------------------- the operator


def _now() -> datetime:
    """The operator's wall clock, for the settlement latency measures (M7.6.3)."""
    return datetime.now(UTC)


class Settler:
    def __init__(
        self,
        registry: Registry,
        db: Engine,
        client: EngineClient,
        settler: str,
        *,
        poll_seconds: float = 0.05,
    ) -> None:
        if registry.deployment.chain_id != ANVIL_CHAIN_ID or registry.w3.eth.chain_id != ANVIL_CHAIN_ID:
            raise SettleError("the settlement operator only runs on a local Anvil chain (31337)")
        self.registry = registry
        self.w3 = registry.w3
        self.db = db
        self.client = client
        self.settler = Web3.to_checksum_address(settler)
        self.spot = registry.contract("CitrusSpotSettlement")
        self.chain_id = registry.deployment.chain_id
        self.poll_seconds = poll_seconds

    # ------------------------------------------------------------------ round

    def run_once(self) -> RoundReport:
        report = RoundReport()
        if not self._check_deployment():
            return report  # nothing indexed yet
        self.recover(report)
        self.sync_chain(report)
        self.pull_fills(report)
        self.settle_pending(report)
        return report

    def _check_deployment(self) -> bool:
        with session_scope(self.db) as s:
            st = s.get(IndexerState, self.chain_id)
            if st is None or st.start_block_hash is None:
                return False
            deployment = f"{self.chain_id}:{st.start_block_hash}"
            bridge = s.get(ExchangeBridgeState, 1)
            if bridge is None:
                s.add(ExchangeBridgeState(id=1, deployment=deployment, cancel_block=-1, cancel_log_index=-1))
            elif bridge.deployment != deployment:
                raise SettleError(
                    f"the engine's log belongs to deployment {bridge.deployment}, the chain is {deployment}: "
                    "run scripts/dev-reset.ps1 (or `citrus exchange-reset` and restart the engine)"
                )
        return True

    def _submit(self, command: dict[str, Any]) -> bool:
        """Sends a command; False if the engine says it was already applied."""
        try:
            self.client.submit(command)
        except EngineError as exc:
            if exc.code in IDEMPOTENT:
                return False
            raise
        return True

    # ------------------------------------------------------------------ 1. chain -> engine

    def sync_chain(self, report: RoundReport) -> None:
        state = self.client.state()
        with session_scope(self.db) as s:
            clock = s.get(SimClockState, 1)
            today = clock.today if clock else 0
            indexed = s.get(IndexerState, self.chain_id)
            cursor = (indexed.projected_block, indexed.projected_log_index) if indexed else (-1, -1)
            commands: list[dict[str, Any]] = []
            fee = s.get(SpotFee, 1)
            if fee is not None and fee.fee_bps != int(state["fee_bps"]):
                # First, so every fill the engine makes from now on is previewed at the chain's rate.
                commands.append({"type": "set_fee", "fee_bps": fee.fee_bps})
            if today > int(state["day"]):
                commands.append({"type": "advance_day", "day": today})
            for lot_id, expiry_day in s.execute(
                select(Lot.lot_id, Lot.expiry_day).where(Lot.expiry_day >= today).order_by(Lot.lot_id)
            ):
                if str(lot_id) not in state["lots"]:
                    commands.append(
                        {"type": "register_lot", "lot_id": str(lot_id), "expiry_day": int(expiry_day)}
                    )
            for trader, epoch in s.execute(
                select(SpotEpoch.trader, SpotEpoch.epoch).order_by(SpotEpoch.trader)
            ):
                if int(epoch) > int(state["epochs"].get(trader, "0")):
                    commands.append({"type": "epoch_changed", "trader": trader, "epoch": str(epoch)})
            for command in commands:
                report.commands += self._submit(command)

            bridge = s.get(ExchangeBridgeState, 1)
            assert bridge is not None
            position = tuple_(ChainEvent.block_number, ChainEvent.log_index)
            cancels = s.scalars(
                select(ChainEvent)
                .where(
                    ChainEvent.chain_id == self.chain_id,
                    ChainEvent.contract == "CitrusSpotSettlement",
                    ChainEvent.event_name == "OrderCancelled",
                    position > tuple_(bridge.cancel_block, bridge.cancel_log_index),
                    position <= tuple_(*cursor),
                )
                .order_by(ChainEvent.block_number, ChainEvent.log_index)
            ).all()
            for event in cancels:
                report.commands += self._submit(
                    {"type": "cancel_on_chain", "order_hash": event.args["orderHash"]}
                )
                bridge.cancel_block, bridge.cancel_log_index = event.block_number, event.log_index

    # ------------------------------------------------------------------ 2. engine -> spot_fills

    def pull_fills(self, report: RoundReport) -> None:
        while True:
            with session_scope(self.db) as s:
                last = s.scalar(select(func.max(SpotFill.fill_id)))
                page = self.client.fills(after=None if last is None else int(last), limit=FILL_PAGE)
                for f in page:
                    s.add(
                        SpotFill(
                            fill_id=int(f["fill_id"]),
                            lot_id=int(f["lot_id"]),
                            maker_hash=f["maker_hash"],
                            taker_hash=f["taker_hash"],
                            maker_side=int(f["maker_side"]),
                            buyer=f["buyer"],
                            seller=f["seller"],
                            amount=int(f["amount"]),
                            price_per_gram=int(f["price_per_gram"]),
                            fee_preview=int(f["fee_preview"]),
                            status="busted" if f["busted"] else "matched",
                            seen_at=_now(),
                        )
                    )
                report.new_fills += len(page)
            if len(page) < FILL_PAGE:
                return

    # ------------------------------------------------------------------ 3. settlement

    def settle_pending(self, report: RoundReport) -> None:
        while True:
            with session_scope(self.db) as s:
                fills = s.scalars(
                    select(SpotFill)
                    .where(SpotFill.status == "matched")
                    .order_by(SpotFill.fill_id)
                    .limit(MAX_FILLS)
                ).all()
                if not fills:
                    return
                nonce = raw_int(rpc(self.w3, "eth_getTransactionCount", [self.settler, "pending"]))
                block = raw_int(rpc(self.w3, "eth_blockNumber", []))
                batch = SpotSettleBatch(nonce=nonce, from_block=block, status="sending")
                s.add(batch)
                s.flush()
                for i, f in enumerate(fills):
                    f.status, f.batch_id, f.batch_index = "sending", batch.batch_id, i
                batch_id = batch.batch_id
            # Recorded (committed) before anything goes out.
            self._send(batch_id)
            self._reconcile(batch_id, report)
            report.batches += 1

    def _calldata(self, batch_id: int) -> str:
        with session_scope(self.db) as s:
            fills = s.scalars(
                select(SpotFill).where(SpotFill.batch_id == batch_id).order_by(SpotFill.batch_index)
            ).all()
            pairs = [(f.maker_hash, f.taker_hash, f.amount) for f in fills]
        tuples = []
        for maker_hash, taker_hash, amount in pairs:
            maker, taker = self.client.order(maker_hash), self.client.order(taker_hash)
            if maker is None or taker is None:
                raise SettleError(f"the engine does not know an order of a fill ({maker_hash}, {taker_hash})")
            (mo, ms), (to, ts) = _engine_order(maker), _engine_order(taker)
            tuples.append((mo.as_tuple(), ms, to.as_tuple(), ts, amount))
        return encode_call(self.spot.functions.settle(tuples))

    def _send(self, batch_id: int) -> None:
        """Signs the batch's transaction (recorded with its hash first), then sends it."""
        self._sign(batch_id)
        self._broadcast(batch_id)

    def _sign(self, batch_id: int) -> None:
        """The node signs the transaction with the unlocked account (no key here); the signed bytes
        and their hash are committed before anything goes out. Nothing is broadcast yet, so a node
        that refuses to sign leaves no transaction behind."""
        data = self._calldata(batch_id)
        with session_scope(self.db) as s:
            batch = s.get(SpotSettleBatch, batch_id)
            assert batch is not None
            if batch.raw_tx is not None:
                return
            # Explicit gas: a node's estimate finds the least gas at which the outer call succeeds, and
            # with try/catch that is a gas at which the fills themselves run out and are caught.
            gas = GAS_BASE + GAS_PER_FILL * self._batch_size(s, batch_id)
            # Explicit fees with room: a resend must still be minable after the base fee has moved.
            base_fee = raw_int(rpc(self.w3, "eth_getBlockByNumber", ["latest", False])["baseFeePerGas"])
            tx = {
                "from": self.settler,
                "to": self.spot.address,
                "data": data,
                "nonce": hex(batch.nonce),
                "gas": hex(gas),
                "maxFeePerGas": hex(2 * base_fee + PRIORITY_FEE_WEI),
                "maxPriorityFeePerGas": hex(PRIORITY_FEE_WEI),
            }
            try:
                raw = str(rpc(self.w3, "eth_signTransaction", [tx]))
            except RpcError as exc:
                self._fail(s, batch, f"the node refused to sign the settle: {exc}")
            batch.raw_tx = raw
            batch.tx_hash = "0x" + Web3.keccak(hexstr=raw).hex().removeprefix("0x")

    def _broadcast(self, batch_id: int) -> None:
        """Sends the recorded bytes. Only an answer from the node can refuse them: if it refused and
        does not know the transaction, nothing was sent and the fills go back. A lost answer (a
        connection error, a timeout) leaves the outcome unknown: the batch stays `sending`, the
        error goes up (`follow` retries) and recovery finds the transaction by its hash or sends
        the same bytes again."""
        with session_scope(self.db) as s:
            batch = s.get(SpotSettleBatch, batch_id)
            assert batch is not None and batch.raw_tx is not None and batch.tx_hash is not None
            raw, tx_hash = batch.raw_tx, batch.tx_hash
        try:
            rpc(self.w3, "eth_sendRawTransaction", [raw])
        except RpcError as exc:
            # "already known", "nonce too low" after our own earlier send: the node has it.
            if not self._known(tx_hash):
                with session_scope(self.db) as s:
                    batch = s.get(SpotSettleBatch, batch_id)
                    assert batch is not None
                    self._fail(s, batch, f"settle refused by the node: {exc}")
        self._mark_sent(batch_id)

    def _known(self, tx_hash: str) -> bool:
        """Whether the node has the transaction, pending or mined."""
        return rpc(self.w3, "eth_getTransactionByHash", [tx_hash]) is not None

    def _mark_sent(self, batch_id: int) -> None:
        with session_scope(self.db) as s:
            batch = s.get(SpotSettleBatch, batch_id)
            assert batch is not None
            batch.status = "sent"
            sent = _now()
            for f in s.scalars(select(SpotFill).where(SpotFill.batch_id == batch_id)):
                f.sent_at = f.sent_at or sent

    def _batch_size(self, s: Any, batch_id: int) -> int:
        return int(
            s.scalar(select(func.count()).select_from(SpotFill).where(SpotFill.batch_id == batch_id)) or 0
        )

    def _fail(self, s: Any, batch: SpotSettleBatch, why: str) -> NoReturn:
        """A whole `settle` that cannot go through is an operator bug: put the fills back, stop."""
        batch.status = "failed"
        for f in s.scalars(select(SpotFill).where(SpotFill.batch_id == batch.batch_id)):
            f.status, f.batch_id, f.batch_index, f.sent_at = "matched", None, None, None
        s.commit()
        raise SettleError(f"batch {batch.batch_id}: {why}")

    def _receipt(self, tx_hash: str) -> dict[str, Any]:
        receipt = rpc(self.w3, "eth_getTransactionReceipt", [tx_hash])
        while receipt is None:
            time.sleep(self.poll_seconds)
            receipt = rpc(self.w3, "eth_getTransactionReceipt", [tx_hash])
        return receipt

    def _reconcile(self, batch_id: int, report: RoundReport) -> None:
        with session_scope(self.db) as s:
            batch = s.get(SpotSettleBatch, batch_id)
            assert batch is not None and batch.tx_hash is not None
            receipt = self._receipt(batch.tx_hash)
            if raw_int(receipt["status"]) != 1:
                self._fail(s, batch, f"settle reverted (tx {batch.tx_hash})")
            decoded = [self.registry.decode(lg) for lg in receipt["logs"]]
            results = sorted(
                (
                    d
                    for d in decoded
                    if d
                    and d.contract == "CitrusSpotSettlement"
                    and d.event_name in ("Settled", "FillFailed")
                ),
                key=lambda d: d.log_index,
            )
            fills = s.scalars(
                select(SpotFill).where(SpotFill.batch_id == batch_id).order_by(SpotFill.batch_index)
            ).all()
            if len(results) != len(fills):
                raise SettleError(
                    f"batch {batch_id}: {len(fills)} fill(s) but {len(results)} result(s) in {batch.tx_hash}"
                )
            done_at, block = _now(), raw_int(receipt["blockNumber"])
            for f, d in zip(fills, results, strict=True):
                if (d.args["makerHash"], d.args["takerHash"]) != (f.maker_hash, f.taker_hash):
                    raise SettleError(f"batch {batch_id}: result {d.log_index} is not fill {f.fill_id}")
                f.tx_hash = batch.tx_hash
                if f.status in ("settled", "busted"):
                    continue
                f.settled_at, f.settled_block = f.settled_at or done_at, block
                if d.event_name == "Settled":
                    f.status = "settled"
                    report.settled += 1
                    continue
                name, culprit = culprit_of(
                    d.args["reason"], f.maker_hash, f.taker_hash, f.buyer, f.maker_side
                )
                # The engine first: if this dies before the commit, the next round sends it again
                # and the engine answers "already busted".
                self._submit({"type": "bust_fill", "fill_id": str(f.fill_id), "culprit": culprit})
                f.status, f.error_name, f.culprit = "busted", name, culprit
                report.busted += 1
                log.warning("fill %s busted (%s), culprit %s", f.fill_id, name, culprit)
            batch.status = "done"

    # ------------------------------------------------------------------ recovery

    def recover(self, report: RoundReport) -> None:
        """Finishes batches a previous run left: `sent` ones are reconciled. A `sending` one that was
        signed is looked up by its hash: the node has it (sent, the answer was lost), or it does not
        and the same bytes go out again. One not signed yet was either sent before signing was
        recorded (an older operator: the account's nonce moved past it, find the transaction) or
        not (sign and send it)."""
        with session_scope(self.db) as s:
            open_batches = [
                (b.batch_id, b.status, b.nonce, b.from_block, b.tx_hash if b.raw_tx else None)
                for b in s.scalars(
                    select(SpotSettleBatch)
                    .where(SpotSettleBatch.status.in_(("sending", "sent")))
                    .order_by(SpotSettleBatch.batch_id)
                )
            ]
        for batch_id, status, nonce, from_block, signed in open_batches:
            if status == "sending" and signed is not None:
                if self._known(signed):
                    log.info("batch %s: the node has its transaction %s (answer lost)", batch_id, signed)
                    self._mark_sent(batch_id)
                elif raw_int(rpc(self.w3, "eth_getTransactionCount", [self.settler, "latest"])) > nonce:
                    raise SettleError(
                        f"batch {batch_id}: nonce {nonce} was used by another transaction than {signed}"
                    )
                else:
                    log.info("batch %s: the node does not have %s; sending it again", batch_id, signed)
                    self._broadcast(batch_id)
            elif status == "sending":
                chain_nonce = raw_int(rpc(self.w3, "eth_getTransactionCount", [self.settler, "latest"]))
                if chain_nonce > nonce:
                    tx_hash = self._find_tx(nonce, from_block)
                    with session_scope(self.db) as s:
                        batch = s.get(SpotSettleBatch, batch_id)
                        assert batch is not None
                        batch.tx_hash, batch.status = tx_hash, "sent"
                    log.info("batch %s: found its transaction %s by nonce %s", batch_id, tx_hash, nonce)
                else:
                    log.info("batch %s: was not sent; sending with nonce %s", batch_id, nonce)
                    self._send(batch_id)
            self._reconcile(batch_id, report)
            report.batches += 1

    def _find_tx(self, nonce: int, from_block: int) -> str:
        latest = raw_int(rpc(self.w3, "eth_blockNumber", []))
        for number in range(from_block, latest + 1):
            block = rpc(self.w3, "eth_getBlockByNumber", [hex(number), True])
            for tx in block["transactions"]:
                if str(tx["from"]).lower() == self.settler.lower() and raw_int(tx["nonce"]) == nonce:
                    return str(tx["hash"]).lower()
        raise SettleError(
            f"nonce {nonce} was used but no transaction of {self.settler} has it since block {from_block}"
        )


# ---------------------------------------------------------------------------- process helpers


@contextmanager
def settle_lock(db: Engine, chain_id: int) -> Iterator[None]:
    """One operator per chain and database (a PostgreSQL session advisory lock, as the indexer)."""
    if db.dialect.name != "postgresql":
        yield
        return
    key = {"ns": SETTLE_LOCK_NAMESPACE, "key": chain_id}
    with db.connect() as conn:
        got = conn.execute(text("SELECT pg_try_advisory_lock(:ns, :key)"), key).scalar()
        conn.commit()
        if not got:
            raise SettleError("another `citrus settle` is running on this database")
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:ns, :key)"), key)
            conn.commit()


TRANSIENT_ERRORS: tuple[type[BaseException], ...] = (
    RequestException,
    OperationalError,
    OSError,
    EngineUnavailable,
)
MAX_BACKOFF_SECONDS = 30.0


def follow(
    settler: Settler,
    interval: float,
    *,
    sleep: Callable[[float], None] = time.sleep,
    max_rounds: int | None = None,
) -> None:
    """Runs rounds forever; an unreachable node, database or engine is retried with backoff."""
    delay, rounds = interval, 0
    while max_rounds is None or rounds < max_rounds:
        rounds += 1
        try:
            report = settler.run_once()
        except TRANSIENT_ERRORS as exc:
            log.warning("settle: %s; retrying in %.0f s", exc.__class__.__name__, delay)
            sleep(delay)
            delay = min(delay * 2, MAX_BACKOFF_SECONDS)
            continue
        if report.commands or report.new_fills or report.batches:
            log.info("settle: %s", report)
        delay = interval
        sleep(delay)


def reset_exchange(db: Engine) -> None:
    """Empties the engine's log and the operator's tables (a new local chain makes them stale).
    The engine must be restarted afterwards: it holds the old state in memory."""
    with session_scope(db) as s:
        for model in (EngineLog, SpotFill, SpotSettleBatch, ExchangeBridgeState):
            s.execute(text(f"TRUNCATE {model.__tablename__}"))
