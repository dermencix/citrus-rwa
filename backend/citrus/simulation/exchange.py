"""The spot exchange inside `citrus simulate` (M7.6.4, ADR-0009).

With a scenario's `exchange:` section the run trades on the real Rust engine and settles on chain,
through the same code as the live stack: the API's order checks (`citrus/exchange/checks.py`, over
the indexed state), the operator (`Settler`), the bots (`Fleet`) and the beneficiaries who offer
part of their Hal share first (`traders/holder.py`'s `offer_price`).

On each day a lot is on the market, `rounds_per_day` rounds of, in order: index the chain, one
operator round (the engine learns the day and new lots, fills settle), holders' offers, then the
fleet. A closing operator round settles the day's fills before the clock moves: an order valid until
today cannot settle tomorrow. What an offer has not sold when it lapses has a last call to the bids at
the Hal's price for a day (`last_call`), then goes back to the Hal queue.

Determinism: one process does everything in order; bot strategies are seeded from the scenario,
order salts from `make_rng(seed, STREAM_EXCHANGE, account)`. Wall-clock times (the engine log's
`logged_at`, the operator's stamps) never reach the summary. The measures use the round as their
clock, not seconds.

The API runs in this process on a loopback port (uvicorn in a thread) over the run's database,
deployment and engine; the engine is a separate process (`cargo run --release` in `engine/`) whose
log must be empty at the start (`dev-reset.ps1` resets it).
"""

import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import Engine, func, select

from citrus.bots.client import ApiClient, ApiRefused, BotAccount
from citrus.bots.common import MarketView, Quote
from citrus.bots.fleet import Fleet, FleetConfig, parse_config, run_bot
from citrus.bots.reader import MarketReader
from citrus.bots.traders.holder import last_call, offer_price
from citrus.config import Settings
from citrus.db.models import EngineLog, ExchangeBridgeState, SpotFill
from citrus.db.session import session_scope
from citrus.exchange.engine_client import EngineClient, EngineError
from citrus.exchange.order import MIN_ORDER_GRAMS, SELL
from citrus.exchange.settler import SETTLER_ANVIL_INDEX, Settler
from citrus.indexer.service import index_once
from citrus.simulation.scenario import STREAM_EXCHANGE, ExchangeSpec, make_rng

if TYPE_CHECKING:
    from citrus.simulation.runner import Simulator

HOLDER_STATEMENT = "Citrus beneficiary (local simulation)"


class ExchangeError(RuntimeError):
    pass


# ---------------------------------------------------------------------------- the API, in process


class LocalApi:
    """The API on a loopback port, over the run's database, deployment and engine."""

    def __init__(self, db: Engine, settings: Settings, deployment: Any) -> None:
        import uvicorn

        from citrus.api.app import create_app
        from citrus.api.deps import get_db, get_deployment, request_session
        from citrus.api.routers.exchange import get_engine_client
        from citrus.config import get_settings
        from citrus.devtools.anvil import free_port

        app = create_app()

        def session() -> Iterator[Any]:
            yield from request_session(db)

        app.dependency_overrides[get_db] = session
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_deployment] = lambda: deployment
        app.dependency_overrides[get_engine_client] = lambda: EngineClient(
            settings.engine_url, settings.engine_timeout_seconds
        )
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning", lifespan="off")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, name="citrus-sim-api", daemon=True)

    def start(self) -> None:
        self.thread.start()
        deadline = time.monotonic() + 15
        while not self.server.started:
            if time.monotonic() > deadline or not self.thread.is_alive():
                raise ExchangeError("the in-process API did not start")
            time.sleep(0.02)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)


# ---------------------------------------------------------------------------- the exchange


@dataclass(slots=True)
class _Offer:
    order_hash: str
    account: str  # scenario actor key
    lot_id: int
    grams: int
    valid_until: int
    last_call: bool = False  # the lapsed rest, offered to the bids at the Hal's price for a day


def seeded_salts(seed: int) -> Callable[[int], Callable[[], int]]:
    """Order salts per Anvil account index: 256 bits from the account's own stream."""

    def for_account(index: int) -> Callable[[], int]:
        rng = make_rng(seed, STREAM_EXCHANGE, index)
        return lambda: int.from_bytes(rng.bytes(32), "big")

    return for_account


class SimExchange:
    def __init__(self, sim: Simulator, settings: Settings) -> None:
        spec = sim.sc.exchange
        assert spec is not None
        self.sim = sim
        self.spec: ExchangeSpec = spec
        self.settings = settings
        self.config: FleetConfig | None = (
            parse_config({"seed": sim.sc.seed, "bots": spec.bots}) if spec.bots else None
        )
        self.salts = seeded_salts(sim.sc.seed)
        self.engine_client = EngineClient(settings.engine_url, settings.engine_timeout_seconds)
        self.api: LocalApi | None = None
        self.reader: MarketReader | None = None
        self.fleet: Fleet | None = None
        self.settler: Settler | None = None
        self.holders: dict[str, BotAccount] = {}
        self.waiting: dict[tuple[str, int], int] = defaultdict(int)  # claimed grams to offer
        self.calls: dict[tuple[str, int], int] = defaultdict(int)  # lapsed grams for the last call
        self.offers: list[_Offer] = []
        self.round = 0
        self.day_round = 0  # rounds run today
        self.log_rounds: list[tuple[int, int]] = []  # (last engine_log seq, round it was written in)
        self.fill_seen: dict[int, int] = {}  # fill -> round the operator saw it
        self.fill_done: dict[int, int] = {}  # fill -> round it settled (or was busted)
        self.reports: list[Any] = []  # the fleet's round reports
        self.refused: dict[str, int] = defaultdict(int)  # holders' offers the API refused, by code
        self.tape: Any = None  # the run's tape, once measured

    # ------------------------------------------------------------------ before the run

    def preflight(self) -> list[str]:
        problems: list[str] = []
        try:
            state = self.engine_client.state()
        except EngineError as exc:
            url = self.settings.engine_url
            return [f"the exchange needs the engine at {url} ({exc}): cargo run --release in engine/"]
        with session_scope(self.sim.engine) as s:
            logged = s.scalar(select(func.count()).select_from(EngineLog)) or 0
            bridged = s.get(ExchangeBridgeState, 1) is not None
            fills = s.scalar(select(func.count()).select_from(SpotFill)) or 0
        if logged or bridged or fills or state.get("lots"):
            problems.append(
                "the engine's log or the operator's tables are not empty: dev-reset.ps1 resets them "
                "(or `citrus exchange-reset` and restart the engine)"
            )
        accounts = len(self.sim.w3.eth.accounts)
        taken = {a.index for a in self.sim.sc.actors} | {SETTLER_ANVIL_INDEX}
        for bot in self.config.bots if self.config else ():
            if bot.account in taken:
                problems.append(f"bot {bot.name}: account #{bot.account} belongs to an actor or the operator")
            if bot.account >= accounts:
                problems.append(f"bot {bot.name}: the node has {accounts} accounts, not #{bot.account}")
        return problems

    def start(self) -> None:
        """The API, the operator, the bots and the holders' accounts (after genesis' deploy checks)."""
        registry = self.sim.registry
        self.api = LocalApi(self.sim.engine, self.settings, registry.deployment)
        self.api.start()
        url = self.api.url
        fee = self.settings.exchange_fee_bps
        self.reader = MarketReader(ApiClient(url), registry, fee)
        operator = list(self.sim.w3.eth.accounts)[SETTLER_ANVIL_INDEX]
        self.settler = Settler(registry, self.sim.engine, self.engine_client, operator)
        if self.config is not None:
            self.fleet = Fleet(registry, self.config, api_url=url, fee_bps=fee, salts=self.salts)
            self.fleet.check()
        if self.spec.holders is not None:
            index = {a.key: a.index for a in self.sim.sc.actors}
            for key in self.holder_keys():
                self.holders[key] = BotAccount(
                    registry,
                    ApiClient(url),
                    self.sim.addr[key],
                    statement=HOLDER_STATEMENT,
                    salt=self.salts(index[key]),
                )

    def stop(self) -> None:
        if self.api is not None:
            self.api.stop()
            self.api = None

    def bot_actors(self) -> list[tuple[str, str, int, str]]:
        """(key, label, Anvil index, kind) of the fleet's bots for the actors table: the market maker
        under the key the live measures look for (`metrics.live.MARKET_MAKER_KEY`), one at most."""
        from citrus.exchange.metrics.live import MARKET_MAKER_KEY

        out: list[tuple[str, str, int, str]] = []
        for bot in self.config.bots if self.config else ():
            mm = bot.kind == "market_maker" and not any(k == MARKET_MAKER_KEY for k, *_ in out)
            key = MARKET_MAKER_KEY if mm else f"bot_{bot.name}"
            label = "Piyasa yapıcı" if mm else f"Bot: {bot.name}"
            out.append((key, label, bot.account, "market_maker" if mm else "bot"))
        return out

    def holder_keys(self) -> list[str]:
        """Who claims produce: the producer and the investors (the trader buys listings instead)."""
        return ["producer", *self.sim.investors]

    def setup(self) -> None:
        """At genesis: the claimers let the exchange move their produce; the bots get their capital
        (the admin's "market maker" / "trader bot" mints) and approvals."""
        spot = self.sim.c["CitrusSpotSettlement"].address
        if self.spec.holders is not None:
            for key in self.holder_keys():
                self.sim.send(self.sim.c["CitrusHarvestToken"].functions.setApprovalForAll(spot, True), key)
        if self.fleet is not None:
            self.fleet.setup(self.sim.addr["admin"])

    # ------------------------------------------------------------------ the day

    def trades_on(self, day: int) -> bool:
        """Whether the exchange runs today: a lot is on the market in a traded marketing year."""
        years = self.spec.marketing_years
        return any(
            lot["expiry"] >= day and (years is None or lot["year"] in years) for lot in self.sim.lots.values()
        )

    def offer(self, account: str, lot_id: int, grams: int) -> None:
        """A beneficiary's share for the exchange, offered in the next round."""
        if grams > 0:
            self.waiting[(account, lot_id)] += grams

    def holder_share(self, to_hal: int, lot_id: int) -> int:
        h = self.spec.holders
        years = self.spec.marketing_years
        if h is None or (years is not None and self.sim.lots[lot_id]["year"] not in years):
            return 0
        return int(to_hal * h.exchange_share)

    def trade_day(self) -> None:
        self.day_round = 0
        for _ in range(self.spec.rounds_per_day):
            self.run_round()
        self.close_day()

    def run_round(self) -> None:
        assert self.reader is not None and self.settler is not None
        self.sync()
        if self.day_round == 0 and any(o.valid_until < self.sim.today for o in self.offers):
            # Offers the engine expired when the day advanced: their rest has its last call.
            index_once(self.sim.engine, self.sim.registry, self.settings)  # what they settled
            self.return_lapsed(closing=False)
        # One read of the market a round, as the live fleet does: the holders' new offers show to
        # the bots in the next round.
        market = self.reader.read()
        if self.waiting:
            self.place_offers(market)
        if self.calls:
            self.place_calls(market)
        for bot in self.fleet.bots if self.fleet is not None else ():
            self.reports.append(run_bot(market, bot))
        self.mark_log()
        self.round += 1
        self.day_round += 1

    def close_day(self) -> None:
        """Settles the day's fills before the clock moves, then sends what the day's last calls (and
        any lapsed offer) did not sell to the Hal."""
        self.sync()
        if any(o.valid_until < self.sim.today or o.last_call for o in self.offers):
            index_once(self.sim.engine, self.sim.registry, self.settings)  # what they settled
            self.return_lapsed(closing=True)

    def sync(self) -> None:
        assert self.settler is not None
        index_once(self.sim.engine, self.sim.registry, self.settings)
        self.settler.run_once()
        self.mark_log()
        self.mark_fills()

    def mark_log(self) -> None:
        with session_scope(self.sim.engine) as s:
            last = s.scalar(select(func.max(EngineLog.seq)))
        if last is not None and (not self.log_rounds or last > self.log_rounds[-1][0]):
            self.log_rounds.append((int(last), self.round))

    def mark_fills(self) -> None:
        with session_scope(self.sim.engine) as s:
            for fill_id, status in s.execute(select(SpotFill.fill_id, SpotFill.status)):
                self.fill_seen.setdefault(int(fill_id), self.round)
                if status in ("settled", "busted"):
                    self.fill_done.setdefault(int(fill_id), self.round)

    def place_offers(self, market: MarketView) -> None:
        h = self.spec.holders
        assert h is not None
        today = self.sim.today
        epochs: dict[str, int] = {}
        for (account, lot_id), grams in sorted(self.waiting.items()):
            lot = market.lot(lot_id)
            price = offer_price(market, lot, grams, h.markup_bps) if lot is not None else 0
            if lot is None or not lot.book_open or grams < MIN_ORDER_GRAMS or price == 0:
                self.give_back(account, lot_id, grams, "not on the market")
                continue
            take = bool(lot.bids) and lot.bids[0].price_per_gram >= price
            valid = min(today + h.offer_days, lot.expiry_day)
            quote = Quote(lot_id, SELL, 0, price, grams, valid, post_only=not take)
            if self.place_holder(account, quote, epochs, call=False):
                self.sim.records["exchange_offers"].append([today, account, lot_id, grams, str(price)])
        self.waiting.clear()

    def place_calls(self, market: MarketView) -> None:
        """The last call: a lapsed offer's rest sells to the bids at or over the Hal's price for it
        (`traders/holder.py`'s `last_call`), for the day; what the bids cannot take goes to the Hal
        now, what the order does not sell at the day's close."""
        today = self.sim.today
        epochs: dict[str, int] = {}
        for (account, lot_id), grams in sorted(self.calls.items()):
            lot = market.lot(lot_id)
            call = last_call(market, lot, grams) if lot is not None and lot.book_open else None
            if call is None:
                self.give_back(account, lot_id, grams, "unsold")
                continue
            price, take = call
            if grams > take:
                self.give_back(account, lot_id, grams - take, "unsold")
            quote = Quote(lot_id, SELL, 0, price, take, today, post_only=False)
            if self.place_holder(account, quote, epochs, call=True):
                self.sim.records["exchange_last_calls"].append([today, account, lot_id, take, str(price)])
        self.calls.clear()

    def place_holder(self, account: str, quote: Quote, epochs: dict[str, int], *, call: bool) -> bool:
        """A holder's sell; a refused one goes back to the Hal."""
        holder = self.holders[account]
        if account not in epochs:
            epochs[account] = int(
                self.sim.read(self.sim.c["CitrusSpotSettlement"].functions.epoch(holder.account))
            )
        try:
            order_hash = holder.place(quote, epochs[account])
        except ApiRefused as exc:
            self.refused[exc.code] += 1
            self.give_back(account, quote.lot_id, quote.amount, exc.code)
            return False
        self.offers.append(
            _Offer(order_hash, account, quote.lot_id, quote.amount, quote.valid_until_day, call)
        )
        return True

    def give_back(self, account: str, lot_id: int, grams: int, why: str) -> None:
        self.sim.enqueue_hal((account, lot_id), grams)
        self.sim.records["exchange_returns"].append([self.sim.today, account, lot_id, grams, why])

    def return_lapsed(self, *, closing: bool) -> None:
        """What lapsed offers did not sell: an offer's rest has its last call (or goes to the Hal
        when holders make none), a last call's rest goes to the Hal. An offer lapses once its last
        day has passed (the engine expired it when the day advanced); a last call at the day's
        close (no round is left before the engine expires it)."""
        assert self.api is not None
        h = self.spec.holders
        api = ApiClient(self.api.url)
        keep: list[_Offer] = []
        for o in self.offers:
            closed = closing and o.last_call
            if o.valid_until >= self.sim.today and not closed:
                keep.append(o)
                continue
            order = api.get_optional(f"/exchange/orders/{o.order_hash}")
            settled = int(order["settled"]) if order else 0
            if not closed and order is not None and order["status"] in ("open", "partially_filled"):
                keep.append(o)  # the engine expires it when the day advances
                continue
            unsold = o.grams - settled
            if unsold <= 0:
                continue
            if o.last_call or h is None or not h.last_call:
                self.give_back(o.account, o.lot_id, unsold, "unsold")
            else:
                self.calls[(o.account, o.lot_id)] += unsold
        self.offers = keep

    # ------------------------------------------------------------------ the end

    def finish(self) -> None:
        """Settles what is left and writes the exchange's records (the fills, in engine order)."""
        if self.settler is None:
            return
        self.sync()
        index_once(self.sim.engine, self.sim.registry, self.settings)
        actor_of = {a.lower(): k for k, a in self.sim.addr.items()}
        accounts = list(self.sim.w3.eth.accounts)
        for bot in self.config.bots if self.config else ():
            actor_of[accounts[bot.account].lower()] = f"bot:{bot.name}"
        with session_scope(self.sim.engine) as s:
            for f in s.scalars(select(SpotFill).order_by(SpotFill.fill_id)):
                self.sim.records["exchange_fills"].append(
                    [
                        int(f.fill_id),
                        int(f.lot_id),
                        actor_of.get(f.buyer, f.buyer),
                        actor_of.get(f.seller, f.seller),
                        int(f.maker_side),
                        int(f.amount),
                        str(int(f.price_per_gram)),
                        f.status,
                    ]
                )

    def settled_grams(self) -> int:
        return sum(r[5] for r in self.sim.records["exchange_fills"] if r[7] == "settled")

    def metrics(self) -> dict[str, Any]:
        """M7.6.3's measures over the whole run, the round as the clock. Off the summary hash."""
        from citrus.db.models import HalProduct, Lot, PriceFeedReport
        from citrus.exchange.metrics.live import FillTimes, LogRow, RefPrices, tape_from_log
        from citrus.exchange.metrics.report import measure

        def round_of(seq: int) -> float:
            for last, r in self.log_rounds:
                if seq <= last:
                    return float(r)
            return float(self.round)

        with session_scope(self.sim.engine) as s:
            rows = [
                LogRow(r.seq, list(r.events), round_of(r.seq))
                for r in s.scalars(select(EngineLog).order_by(EngineLog.seq))
            ]
            lots = {int(lot.lot_id): (int(lot.crop_id), int(lot.grade)) for lot in s.scalars(select(Lot))}
            refs = RefPrices(
                (
                    ((int(r.crop_id), int(r.grade)), int(r.day), int(r.price_per_gram))
                    for r in s.scalars(select(PriceFeedReport))
                ),
                {
                    (int(h.crop_id), int(h.grade)): int(h.ref_price_per_gram)
                    for h in s.scalars(select(HalProduct))
                },
            )
            statuses = dict(s.execute(select(SpotFill.fill_id, SpotFill.status)).all())
        fills = [
            FillTimes(
                int(fid),
                str(status),
                self.fill_seen.get(int(fid)),
                self.fill_done.get(int(fid)),
                self.fill_done.get(int(fid)),
            )
            for fid, status in sorted(statuses.items())
        ]
        tape = tape_from_log(rows, lots, refs, fills)
        tape.unit = "round"
        self.tape = tape
        options: dict[str, Any] = {"horizons": (1.0, float(self.spec.rounds_per_day))}
        mm = next((b for b in self.config.bots if b.kind == "market_maker"), None) if self.config else None
        if mm is not None:
            options["participant"] = list(self.sim.w3.eth.accounts)[mm.account].lower()
        out = measure(tape, **options)
        out["rounds"] = self.round
        out["holders_refused"] = dict(self.refused)
        out["bots_rejected"] = sum(len(r.rejected) for r in self.reports)
        return out
