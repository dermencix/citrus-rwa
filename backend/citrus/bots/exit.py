"""Leaving a lot before it expires (M7.6): the last days' rule every bot that holds produce follows,
and the exit sale to the Hal. Pure.

A lot is worth nothing after its last day, so a bot stops buying `stop_buy_days` before it, sells
cheaper from `exit_days`, and from `hal_exit_days` cancels what it has open and, once nothing of the
lot is open or unsettled, sells the rest to the Hal: as much as the Hal's daily quota (shared by
the lots of a product) and its budget allow.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from citrus.bots.common import BPS, HalProduct, HalSale, hal_sellable, hal_total


def may_buy(days_left: int, stop_buy_days: int, hal_exit_days: int) -> bool:
    return days_left > max(stop_buy_days, hal_exit_days)


def may_sell(days_left: int, hal_exit_days: int) -> bool:
    """On the exchange; in the Hal window everything is cancelled instead."""
    return days_left > hal_exit_days


def in_hal_exit(days_left: int, hal_exit_days: int) -> bool:
    return 0 <= days_left <= hal_exit_days


def exit_discount_bps(days_left: int, exit_days: int, discount_bps: int) -> int:
    return discount_bps if days_left <= exit_days else 0


@dataclass(frozen=True, slots=True)
class ExitLot:
    lot_id: int
    crop_id: int
    grade: int
    held_g: int
    busy: bool  # the bot has open orders or unsettled fills in the lot


def hal_exit(
    lots: Iterable[ExitLot],
    hal: Mapping[tuple[int, int], HalProduct],
    hal_budget: int,
    slippage_bps: int,
) -> tuple[list[HalSale], list[str]]:
    """Hal sales for the lots in their exit window, in lot order, sharing the Hal's quota and
    budget; and notes on what is left."""
    sales: list[HalSale] = []
    notes: list[str] = []
    room_used: dict[tuple[int, int], int] = {}
    budget_left = hal_budget
    for lot in sorted(lots, key=lambda x: x.lot_id):
        if lot.held_g == 0:
            continue
        if lot.busy:
            notes.append(f"lot {lot.lot_id}: exit waits for its open orders and unsettled fills")
            continue
        p = hal.get((lot.crop_id, lot.grade))
        if p is None or p.ref_price_per_gram == 0:
            notes.append(f"lot {lot.lot_id}: the Hal does not buy this product; {lot.held_g} g left")
            continue
        key = (lot.crop_id, lot.grade)
        used = room_used.get(key, 0)
        product = HalProduct(p.ref_price_per_gram, p.daily_limit_g, p.slope_bps, p.bought_today_g + used)
        grams = hal_sellable(product, lot.held_g, budget_left)
        if grams == 0:
            notes.append(f"lot {lot.lot_id}: the Hal cannot take more today; {lot.held_g} g left")
            continue
        total = hal_total(product, grams, budget_left)
        assert total is not None
        min_price = (total // grams) * (BPS - slippage_bps) // BPS
        sales.append(HalSale(lot.lot_id, grams, min_price, total))
        room_used[key] = used + grams
        budget_left -= total
        if grams < lot.held_g:
            notes.append(f"lot {lot.lot_id}: the Hal takes {grams} of {lot.held_g} g today")
    return sales, notes
