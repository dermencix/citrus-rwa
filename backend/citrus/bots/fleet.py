"""A fleet of bots in one process (M7.6.2): the market maker and the traders of a config file,
each on its own Anvil account, run in turn every round. The market is read once per round; each bot
reads its own account, decides, and acts. One bot's failure does not stop the others.

Config (YAML):

    seed: 1                      # bot seeds default to seed*1000 + position
    bots:
      - name: mm
        kind: market_maker       # market_maker | trader | consumer | arbitrage
        account: 19              # Anvil account index
        capital_sim: 100000      # `citrus bots setup` tops the balance up to this
        params: {...}            # MarketMakerParams / the strategy's parameters
      - name: noise-1
        kind: trader
        preset: noise            # noise | fundamentalist | chartist | informed
        account: 20
        capital_sim: 5000
        limits: {...}            # TraderParams overrides (budget and risk limits)
        params: {...}            # HeterogeneousParams overrides
"""

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import requests
import yaml
from sqlalchemy.engine import Engine

from citrus.bots.client import ApiClient, ApiUnavailable, BotAccount, BotError, RoundReport, bot_lock
from citrus.bots.common import MarketView, Strategy
from citrus.bots.market_maker import MarketMakerStrategy
from citrus.bots.params import SIM, MarketMakerParams
from citrus.bots.reader import AccountReader, MarketReader
from citrus.bots.traders import make_trader
from citrus.chain.registry import Registry, RpcError

log = logging.getLogger("citrus.bots")

KINDS = ("market_maker", "trader", "consumer", "arbitrage", "holder")
TRADER_ACCOUNTS = range(20, 30)  # Anvil accounts for trader bots (19: market maker)
MINT_REASONS = {"market_maker": "market maker"}
DEFAULT_MINT_REASON = "trader bot"


@dataclass(frozen=True, slots=True)
class BotSpec:
    name: str
    kind: str
    account: int
    capital_wei: int
    seed: int
    preset: str | None = None
    limits: dict[str, Any] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def mint_reason(self) -> str:
        return MINT_REASONS.get(self.kind, DEFAULT_MINT_REASON)


@dataclass(frozen=True, slots=True)
class FleetConfig:
    seed: int
    bots: tuple[BotSpec, ...]


def parse_config(raw: dict[str, Any]) -> FleetConfig:
    seed = int(raw.get("seed", 0))
    bots: list[BotSpec] = []
    names: set[str] = set()
    accounts: set[int] = set()
    for i, b in enumerate(raw.get("bots") or []):
        unknown = set(b) - {"name", "kind", "account", "capital_sim", "seed", "preset", "limits", "params"}
        if unknown:
            raise ValueError(f"bot #{i}: unknown key(s) {', '.join(sorted(unknown))}")
        kind = str(b.get("kind", ""))
        if kind not in KINDS:
            raise ValueError(f"bot #{i}: kind must be one of {', '.join(KINDS)}")
        name = str(b.get("name") or f"{kind}-{i}")
        account = int(b["account"])
        if name in names or account in accounts:
            raise ValueError(f"bot {name}: names and accounts must be unique")
        names.add(name)
        accounts.add(account)
        bots.append(
            BotSpec(
                name=name,
                kind=kind,
                account=account,
                capital_wei=int(b.get("capital_sim", 0)) * SIM,
                seed=int(b["seed"]) if "seed" in b else seed * 1000 + i,
                preset=b.get("preset"),
                limits=dict(b.get("limits") or {}),
                params=dict(b.get("params") or {}),
            )
        )
    if not bots:
        raise ValueError("the config has no bots")
    config = FleetConfig(seed, tuple(bots))
    for spec in config.bots:
        make_strategy(spec)  # every bot's parameters are checked before anything runs
    return config


def load_config(path: Path) -> FleetConfig:
    return parse_config(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def make_strategy(spec: BotSpec) -> Strategy:
    """The bot's strategy. Its capital limit is `capital_sim` unless its parameters say otherwise."""
    if spec.kind == "market_maker":
        params = {"capital_cap_wei": spec.capital_wei, **spec.params} if spec.capital_wei else spec.params
        return MarketMakerStrategy(MarketMakerParams.from_mapping(params))
    limits = {"capital_wei": spec.capital_wei, **spec.limits} if spec.capital_wei else spec.limits
    return make_trader(spec.kind, preset=spec.preset, limits=limits, params=spec.params, seed=spec.seed)


@dataclass
class FleetBot:
    name: str
    strategy: Strategy
    account: BotAccount
    reader: AccountReader
    spec: BotSpec | None = None


def run_bot(market: MarketView, bot: FleetBot) -> RoundReport:
    """One bot's round on a market already read."""
    view = bot.reader.read()
    decision = bot.strategy.decide(market, view)
    report = RoundReport(
        bot=bot.name,
        day=market.day,
        lots=len(market.lots),
        kept=decision.kept,
        position_g=decision.position_g,
        budget_wei=decision.budget,
        commitment_wei=decision.commitment,
        notes=list(decision.actions.notes),
    )
    bot.account.apply(decision.actions, report)
    return report


class Fleet:
    def __init__(
        self,
        registry: Registry,
        config: FleetConfig,
        *,
        api_url: str,
        fee_bps: int,
        http: Callable[[], Any] | None = None,
        salts: Callable[[int], Callable[[], int]] | None = None,
    ) -> None:
        """`salts(account index)` gives a bot its order salts (default: random); `citrus simulate`
        passes seeded ones so the same seed signs the same orders."""
        self.registry = registry
        self.config = config
        accounts = list(registry.w3.eth.accounts)

        def client() -> ApiClient:
            return ApiClient(api_url, http=http() if http else None)

        self.market = MarketReader(client(), registry, fee_bps)
        self.bots: list[FleetBot] = []
        for spec in config.bots:
            if spec.account >= len(accounts):
                raise BotError(f"bot {spec.name}: the node has {len(accounts)} accounts, not #{spec.account}")
            api = client()  # its own session: its own SIWE cookie
            address = accounts[spec.account]
            self.bots.append(
                FleetBot(
                    spec.name,
                    make_strategy(spec),
                    BotAccount(
                        registry,
                        api,
                        address,
                        statement=f"Citrus bot {spec.name} (local simulation)",
                        **({"salt": salts(spec.account)} if salts else {}),
                    ),
                    AccountReader(api, registry, address),
                    spec,
                )
            )

    def check(self) -> None:
        for bot in self.bots:
            bot.account.check()

    def setup(self, admin: str) -> dict[str, list[str]]:
        done: dict[str, list[str]] = {}
        for bot in self.bots:
            spec = bot.spec
            assert spec is not None
            done[bot.name] = bot.account.setup(
                spec.capital_wei, admin, spec.mint_reason, hal=spec.kind != "consumer"
            )
        return done

    def run_once(self) -> list[RoundReport]:
        self.check()
        market = self.market.read()
        reports: list[RoundReport] = []
        for bot in self.bots:
            try:
                reports.append(run_bot(market, bot))
            except (ApiUnavailable, RpcError, requests.RequestException) as exc:
                log.warning("%s: round skipped: %s", bot.name, exc)
                reports.append(RoundReport(bot=bot.name, day=market.day, rejected=["skipped"]))
        return reports

    def cancel_all(self) -> dict[str, int]:
        return {bot.name: bot.account.cancel_all() for bot in self.bots}

    def cancel_all_on_chain(self) -> dict[str, str]:
        return {bot.name: bot.account.cancel_all_on_chain() for bot in self.bots}

    @contextmanager
    def locks(self, db: Engine) -> Iterator[None]:
        with ExitStack() as stack:
            for bot in self.bots:
                stack.enter_context(bot_lock(db, self.registry.deployment.chain_id, bot.account.account))
            yield


def only(config: FleetConfig, names: list[str]) -> FleetConfig:
    """The config with only the named bots (all when `names` is empty)."""
    if not names:
        return config
    unknown = set(names) - {b.name for b in config.bots}
    if unknown:
        raise ValueError(f"no such bot(s): {', '.join(sorted(unknown))}")
    return replace(config, bots=tuple(b for b in config.bots if b.name in names))


def follow(
    runner: Any,
    interval: float,
    *,
    on_round: Callable[[Any], None] = lambda r: log.info("%s", r),
    sleep: Callable[[float], None] = time.sleep,
    max_rounds: int | None = None,
) -> None:
    """Runs rounds until stopped. An unavailable API or engine skips the round; a node error too
    (Anvil restarting); a wrong chain or account (BotError) stops the bots."""
    rounds = 0
    while max_rounds is None or rounds < max_rounds:
        rounds += 1
        try:
            on_round(runner.run_once())
        except (ApiUnavailable, RpcError, requests.RequestException) as exc:
            log.warning("round skipped: %s", exc)
        sleep(interval)
