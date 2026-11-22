"""The market maker on its own (M7.6.1): one bot, Anvil account 19, the M7.6.2 fleet parts.

`citrus bots mm` uses this; `citrus bots run` runs the market maker with the traders instead.
"""

import secrets
from collections.abc import Callable

from citrus.bots.client import (
    ANVIL_CHAIN_ID,
    UNLIMITED,
    ApiClient,
    ApiRefused,
    ApiUnavailable,
    BotAccount,
    BotError,
    RoundReport,
    bot_lock,
)
from citrus.bots.fleet import FleetBot, follow, run_bot
from citrus.bots.market_maker import MarketMakerStrategy
from citrus.bots.params import MarketMakerParams
from citrus.bots.reader import AccountReader, MarketReader
from citrus.chain.registry import Registry

MM_ANVIL_INDEX = 19  # 17 = price feeder, 18 = exchange operator
MINT_REASON = "market maker"

__all__ = [
    "ANVIL_CHAIN_ID",
    "MINT_REASON",
    "MM_ANVIL_INDEX",
    "UNLIMITED",
    "ApiClient",
    "ApiRefused",
    "ApiUnavailable",
    "BotError",
    "MarketMakerRunner",
    "RoundReport",
    "bot_lock",
    "follow",
]


class MarketMakerRunner:
    def __init__(
        self,
        registry: Registry,
        api: ApiClient,
        account: str,
        params: MarketMakerParams,
        *,
        fee_bps: int,
        salt: Callable[[], int] = lambda: secrets.randbits(256),
    ) -> None:
        self.registry = registry
        self.w3 = registry.w3
        self.market = MarketReader(api, registry, fee_bps)
        statement = "Citrus market maker (local simulation bot)"
        bot = BotAccount(registry, api, account, statement=statement, salt=salt)
        self.bot = FleetBot("mm", MarketMakerStrategy(params), bot, AccountReader(api, registry, account))
        self.account = bot.account

    def check(self) -> None:
        self.bot.account.check()

    def setup(self, capital_wei: int, admin: str) -> list[str]:
        return self.bot.account.setup(capital_wei, admin, MINT_REASON)

    def run_once(self) -> RoundReport:
        self.check()
        return run_bot(self.market.read(), self.bot)

    def cancel_all(self) -> int:
        return self.bot.account.cancel_all()

    def cancel_all_on_chain(self) -> str:
        return self.bot.account.cancel_all_on_chain()
