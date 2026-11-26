"""Order intake checks of the API (ADR-0009, M7.4): what the API verifies before an order reaches
the engine. Everything is read from one database snapshot (projections and `spot_fills`) plus the
trader's open orders and the fills the operator has not pulled yet, from the engine; the chain is
not read.

Balance and approval must cover this order together with what the trader has already committed on
the same side: the remaining part of its open orders and its matched fills that are not settled
yet, whether the operator has pulled them into `spot_fills` or not (M7.6.4: while the operator is
down, fills pile up in the engine only). A buy also reserves the taker fee (worst case: the order
may take). This does not make busted fills impossible (a balance can still move on chain), it makes
them rare.

A fill stays committed until the balances the check reads include it (M7 review P2). The operator
marks a fill `settled` as soon as its receipt is in, but the projected balances move only when the
indexer projects that block; in between, a fill that no longer counted would let the same grams or
SIM back an order twice. So a `settled` fill counts until its `Settled` event is projected
(`spot_settlements`, written in the same projector commit as the balances and read from the same
snapshot).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

from eth_account import Account
from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import Session

from citrus.db.models import (
    Lot,
    LotBalance,
    OperatorApproval,
    SimAllowance,
    SimBalance,
    SpotEpoch,
    SpotFee,
    SpotFill,
    SpotOrderState,
    SpotSettlement,
)
from citrus.domain.lots import lot_status
from citrus.exchange.order import BUY, MIN_ORDER_GRAMS, PRICE_TICK, SELL, Order, order_hash

BPS = 10_000
PENDING = ("matched", "sending")  # spot_fills not settled or busted yet


@dataclass(frozen=True)
class Rejection:
    code: str
    message: str


@dataclass(frozen=True)
class Context:
    chain_id: int
    settlement: str  # CitrusSpotSettlement address, lowercase
    today: int
    fee_bps: int


def fee_bps(db: Session, fallback: int) -> tuple[int, Literal["chain", "config"]]:
    """(the taker fee in force, where it comes from). The projected `FeeSet` (the chain's rate, the
    one settlement charges); `fallback` (the setting) only on a deployment that never emitted one."""
    row = db.get(SpotFee, 1)
    return (row.fee_bps, "chain") if row is not None else (fallback, "config")


def committed_fill() -> ColumnElement[bool]:
    """`spot_fills` rows that still count against their buyer's SIM and their seller's grams: not
    settled yet, or settled in a block the projection has not reached (no `Settled` row yet)."""
    projected = exists().where(
        SpotSettlement.tx_hash == SpotFill.tx_hash,
        SpotSettlement.maker_hash == SpotFill.maker_hash,
        SpotSettlement.taker_hash == SpotFill.taker_hash,
    )
    return or_(SpotFill.status.in_(PENDING), and_(SpotFill.status == "settled", ~projected))


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def buy_cost(notional: int, fee_bps: int) -> int:
    """SIM a buy order may need: its value plus the taker fee, rounded up."""
    return _ceil_div(notional * (BPS + fee_bps), BPS)


def check_order(
    db: Session,
    ctx: Context,
    order: Order,
    signature: bytes,
    open_orders: list[dict[str, Any]],
    unpulled: Iterable[dict[str, Any]] = (),
) -> tuple[str, Rejection | None]:
    """The order's hash, and why it is refused (or None). `open_orders` are the trader's open
    orders as the engine lists them (`GET /orders?trader=`); `unpulled` the engine's fills after the
    last one in `spot_fills` (`GET /fills?after=`), anyone's."""
    digest = order_hash(order, ctx.chain_id, ctx.settlement)
    h = "0x" + digest.hex()
    trader = order.trader.lower()

    if order.side not in (BUY, SELL):
        return h, Rejection("invalid_side", "side must be 0 (buy) or 1 (sell)")
    if order.price_per_gram <= 0 or order.price_per_gram % PRICE_TICK:
        return h, Rejection("invalid_price_tick", "price must be a positive multiple of 0.01 SIM/kg")
    if order.amount < MIN_ORDER_GRAMS:
        return h, Rejection("order_too_small", "an order is at least 1 kg")
    try:
        signer = Account._recover_hash(digest, signature=signature)  # pyright: ignore[reportPrivateUsage]
    except Exception:
        signer = None
    if signer is None or signer.lower() != trader:
        return h, Rejection("invalid_signature", "the signature does not recover to the trader")

    lot = db.get(Lot, order.lot_id)
    if lot is None:
        return h, Rejection("unknown_lot", "no such lot")
    if lot_status(ctx.today, lot.expiry_day, lot.total_supply) != "Active" or lot.total_supply == 0:
        return h, Rejection("lot_not_active", "the lot is expired or has no supply")
    if order.valid_until_day < ctx.today:
        return h, Rejection("order_expired", "the order's last day is before today")
    epoch = db.get(SpotEpoch, trader)
    current = epoch.epoch if epoch else 0
    if order.epoch != current:
        return h, Rejection("stale_epoch", f"order epoch {order.epoch} is not the trader's epoch {current}")
    state = db.get(SpotOrderState, h)
    if state is not None and state.cancelled:
        return h, Rejection("cancelled_on_chain", "this order was cancelled on chain")

    same_side = [o for o in open_orders if int(o["order"]["side"]) == order.side]
    waiting = [f for f in unpulled if not f["busted"]]
    if order.side == SELL:
        committed = sum(int(o["remaining"]) for o in same_side if int(o["order"]["lotId"]) == order.lot_id)
        committed += (
            db.scalar(
                select(func.coalesce(func.sum(SpotFill.amount), 0)).where(
                    SpotFill.seller == trader, SpotFill.lot_id == order.lot_id, committed_fill()
                )
            )
            or 0
        )
        committed += sum(
            int(f["amount"]) for f in waiting if f["seller"] == trader and int(f["lot_id"]) == order.lot_id
        )
        held = db.get(LotBalance, (order.lot_id, trader))
        if (held.balance if held else 0) < int(committed) + order.amount:
            return h, Rejection(
                "insufficient_lot_balance", "lot balance does not cover open sells and this order"
            )
        approval = db.get(OperatorApproval, ("harvest", trader, ctx.settlement))
        if approval is None or not approval.approved:
            return h, Rejection("lot_not_approved", "the exchange is not approved for the harvest token")
        return h, None

    notional = sum(int(o["remaining"]) * int(o["order"]["pricePerGram"]) for o in same_side)
    notional += order.amount * order.price_per_gram
    need = buy_cost(notional, ctx.fee_bps)
    for f in db.scalars(select(SpotFill).where(SpotFill.buyer == trader, committed_fill())):
        need += f.amount * int(f.price_per_gram) + (int(f.fee_preview) if f.maker_side == SELL else 0)
    for f in waiting:
        if f["buyer"] == trader:
            fee = int(f["fee_preview"]) if int(f["maker_side"]) == SELL else 0
            need += int(f["amount"]) * int(f["price_per_gram"]) + fee
    balance = db.get(SimBalance, trader)
    if (int(balance.balance) if balance else 0) < need:
        return h, Rejection("insufficient_sim", "SIM balance does not cover open buys, fees and this order")
    allowance = db.get(SimAllowance, (trader, ctx.settlement))
    if (int(allowance.amount) if allowance else 0) < need:
        return h, Rejection("sim_not_approved", "SIM allowance for the exchange is too low")
    return h, None
