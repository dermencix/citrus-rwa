"""Market maker parameters (M7.6.1): every field has a range, checked on construction.

Integers only, as on chain: basis points, grams and SIM-wei. The defaults and their sources are in
docs/research/m7-6-piyasa-yapici.md.
"""

from dataclasses import dataclass, fields
from typing import Any

SIM = 10**18
KG = 1_000

# field -> (lowest, highest); both inclusive
RANGES: dict[str, tuple[int, int]] = {
    "half_spread_bps": (10, 2_000),  # distance of the best quotes from the Hal reference
    "min_half_spread_bps": (0, 2_000),  # the edge a bid keeps even when it competes with the Hal
    "level_step_bps": (1, 2_000),  # distance between ladder levels
    "levels": (1, 10),  # quotes per side and lot
    "size_g": (KG, 1_000 * KG),  # first level's size, at least the exchange minimum (1 kg)
    "size_growth_bps": (10_000, 30_000),  # each deeper level is this much bigger (1.0 to 3.0)
    "skew_max_bps": (0, 2_000),  # how far a full lot inventory shifts both sides down
    "inv_cap_lot_g": (KG, 100_000 * KG),  # grams held or being bought, per lot
    "inv_cap_total_g": (KG, 1_000_000 * KG),  # the same over every lot
    "capital_cap_wei": (SIM, 10**12 * SIM),  # SIM the open bids and unsettled buys may tie up
    "max_lots": (1, 100),  # lots bid on at once
    "stop_buy_days": (0, 60),  # no bids when the lot has this many days left or fewer
    "exit_days": (0, 60),  # asks come down from this many days left
    "exit_discount_bps": (0, 2_000),  # how far they come down
    "hal_exit_days": (0, 30),  # the rest is sold to the Hal from this many days left
    "hal_slippage_bps": (0, 2_000),  # lowest Hal price accepted, below the quote
    "requote_bps": (0, 1_000),  # an order this close to its target stays in the book
    "order_life_days": (1, 30),  # an order's last day: today + this (capped at the lot's expiry)
}


@dataclass(frozen=True, slots=True)
class MarketMakerParams:
    half_spread_bps: int = 150
    min_half_spread_bps: int = 50
    level_step_bps: int = 100
    levels: int = 3
    size_g: int = 20 * KG
    size_growth_bps: int = 10_000
    skew_max_bps: int = 200
    inv_cap_lot_g: int = 500 * KG
    inv_cap_total_g: int = 2_000 * KG
    capital_cap_wei: int = 100_000 * SIM
    max_lots: int = 10
    stop_buy_days: int = 2
    exit_days: int = 3
    exit_discount_bps: int = 200
    hal_exit_days: int = 0
    hal_slippage_bps: int = 100
    requote_bps: int = 50
    order_life_days: int = 1

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            low, high = RANGES[f.name]
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                raise ValueError(f"{f.name} must be an integer in [{low}, {high}], got {value!r}")
        if self.min_half_spread_bps > self.half_spread_bps:
            raise ValueError("min_half_spread_bps must not exceed half_spread_bps")
        if self.inv_cap_lot_g > self.inv_cap_total_g:
            raise ValueError("inv_cap_lot_g must not exceed inv_cap_total_g")
        if self.stop_buy_days < self.hal_exit_days:
            raise ValueError("stop_buy_days must be at least hal_exit_days (no bids while exiting)")
        # The deepest level must stay a positive price.
        deepest = self.half_spread_bps + self.skew_max_bps + (self.levels - 1) * self.level_step_bps
        if deepest >= 10_000:
            raise ValueError("half spread + skew + ladder depth must stay below 100%")

    @classmethod
    def from_mapping(cls, values: dict[str, Any]) -> MarketMakerParams:
        unknown = set(values) - set(RANGES)
        if unknown:
            raise ValueError(f"unknown market maker parameter(s): {', '.join(sorted(unknown))}")
        return cls(**values)
