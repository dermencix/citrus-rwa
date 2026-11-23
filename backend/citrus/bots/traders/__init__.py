"""Trader bots (M7.6.2): the heterogeneous trader and its presets, the consumer buyer, the Hal
arbitrageur and (M7.6.4) the holder seller, all on the shared limits of `base.py`."""

from typing import Any

from citrus.bots.traders.arbitrage import ArbitrageParams, HalArbitrageur, arbitrage_trader_params
from citrus.bots.traders.base import Trader, TraderParams
from citrus.bots.traders.consumer import ConsumerBuyer, ConsumerParams, consumer_trader_params
from citrus.bots.traders.heterogeneous import PRESETS, make_heterogeneous
from citrus.bots.traders.holder import HolderParams, HolderSeller, holder_trader_params

KINDS = ("trader", "consumer", "arbitrage", "holder")


def make_trader(
    kind: str, *, preset: str | None, limits: dict[str, Any], params: dict[str, Any], seed: int
) -> Trader:
    """A trader from a bot config entry: `limits` override the kind's default TraderParams,
    `params` its strategy parameters."""
    from dataclasses import replace

    if kind == "trader":
        base = replace(TraderParams(), **limits)
        return make_heterogeneous(preset or "noise", params, base, seed)
    if kind == "consumer":
        base = replace(consumer_trader_params(), **limits)
        if "crops" in params:
            params = {**params, "crops": tuple(params["crops"])}
        return ConsumerBuyer(base, ConsumerParams(**params), seed)
    if kind == "arbitrage":
        base = replace(arbitrage_trader_params(), **limits)
        return HalArbitrageur(base, ArbitrageParams(**params), seed)
    if kind == "holder":
        base = replace(holder_trader_params(), **limits)
        return HolderSeller(base, HolderParams(**params), seed)
    raise ValueError(f"unknown bot kind {kind!r}; choose from market_maker, {', '.join(KINDS)}")


__all__ = ["KINDS", "PRESETS", "Trader", "TraderParams", "make_trader"]
