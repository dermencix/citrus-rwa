"""Market maker runner (M7.6.1): reads what the bot sees, asks the strategy what to do, does it.

A local actor tool like the price feeder and `citrus settle`: it only runs on Anvil (31337), uses
the unlocked Anvil account 19 and holds no key. It is an ordinary exchange user, with no privilege
anywhere: orders are signed (`eth_signTypedData_v4`) and sent to the API, which checks them like
anyone's; cancels go through the API after a SIWE sign-in (`personal_sign`); the exit sale to the
Hal is an ordinary `sellToHal` transaction.

What it reads: the indexed state through the API (clock, lots, portfolio, the engine's book and
the bot's orders, the bot's fills), and from the chain only what is not indexed or must be current:
the Hal's products, quota and budget, the feed's fresh prices, the SIM allowance and the epoch.
"""

import logging
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from typing import Any

import requests
from sqlalchemy import text
from sqlalchemy.engine import Engine
from web3 import Web3

from citrus.auth.sessions import utcnow
from citrus.auth.siwe import SiweMessage
from citrus.bots.market_maker import (
    HalProduct,
    Level,
    LotView,
    OwnOrder,
    PendingFill,
    Plan,
    Quote,
    Snapshot,
    plan,
)
from citrus.bots.params import MarketMakerParams
from citrus.chain.actor import TxReverted, send_checked
from citrus.chain.registry import Registry, RpcError, call, rpc
from citrus.exchange.order import BUY, SELL, Order, sign_order

log = logging.getLogger("citrus.bots")

ANVIL_CHAIN_ID = 31337
MM_ANVIL_INDEX = 19  # 17 = price feeder, 18 = exchange operator
UNLIMITED = 2**256 - 1
BOOK_DEPTH = 100
PENDING = ("matched", "sending")
MINT_REASON = "market maker"
LOCK_NAMESPACE = 0x43_4D_4D_42  # "CMMB"


class BotError(RuntimeError):
    """Fatal: wrong chain, unknown account, missing contract."""


class ApiUnavailable(RuntimeError):
    """The API or the engine behind it is not answering; the round is skipped."""


class ApiRefused(RuntimeError):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code


# ---------------------------------------------------------------------------- the API


class ApiClient:
    """The few API calls the bot makes, over one HTTP session (it keeps the SIWE cookie)."""

    def __init__(self, base_url: str, timeout: float = 5.0, *, http: Any | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        # Anything with `requests.Session.request`'s shape (tests pass the API's TestClient).
        self.http = http if http is not None else requests.Session()

    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        try:
            response = self.http.request(method, self.base_url + path, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise ApiUnavailable(f"{self.base_url}: {exc.__class__.__name__}") from exc
        if response.status_code == 503:
            raise ApiUnavailable(f"{path}: {response.text[:200]}")
        return response

    @staticmethod
    def _refused(response: requests.Response) -> ApiRefused:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text
        if isinstance(detail, dict):
            return ApiRefused(response.status_code, str(detail.get("code")), str(detail.get("message")))
        return ApiRefused(response.status_code, "http_error", str(detail))

    def get(self, path: str, **params: Any) -> Any:
        response = self._request("GET", path, params=params)
        if response.status_code >= 400:
            raise self._refused(response)
        return response.json()

    def get_optional(self, path: str, **params: Any) -> Any | None:
        """None on 404."""
        response = self._request("GET", path, params=params)
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise self._refused(response)
        return response.json()

    def get_pages(self, path: str, after: str | None = None, **params: Any) -> list[Any]:
        """Every page of a keyset-paged list (`X-Next-Cursor`)."""
        rows: list[Any] = []
        while True:
            query = {**params, "limit": 1000, **({"after": after} if after else {})}
            response = self._request("GET", path, params=query)
            if response.status_code >= 400:
                raise self._refused(response)
            rows.extend(response.json())
            after = response.headers.get("X-Next-Cursor")
            if not after:
                return rows

    def post(self, path: str, body: Any | None = None) -> Any:
        response = self._request("POST", path, json=body)
        if response.status_code >= 400:
            raise self._refused(response)
        return response.json()


# ---------------------------------------------------------------------------- the round


@dataclass
class RoundReport:
    day: int = 0
    lots: int = 0  # lots the bot saw
    placed: int = 0
    cancelled: int = 0
    kept: int = 0
    rejected: list[str] = field(default_factory=list)  # API reject codes of this round
    hal_sold_g: int = 0
    hal_paid_wei: int = 0
    position_g: int = 0
    budget_wei: int = 0
    commitment_wei: int = 0
    notes: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        parts = [
            f"day {self.day}",
            f"{self.lots} lot(s)",
            f"placed {self.placed}",
            f"cancelled {self.cancelled}",
            f"kept {self.kept}",
            f"position {self.position_g / 1000:g} kg",
            f"capital {self.commitment_wei / 10**18:,.2f}/{self.budget_wei / 10**18:,.2f} SIM",
        ]
        if self.hal_sold_g:
            parts.append(
                f"sold to the Hal {self.hal_sold_g / 1000:g} kg for {self.hal_paid_wei / 10**18:,.2f} SIM"
            )
        if self.rejected:
            parts.append(f"rejected {', '.join(self.rejected)}")
        return " · ".join(parts)

    def to_json(self) -> dict[str, Any]:
        out = asdict(self)
        for key in ("hal_paid_wei", "budget_wei", "commitment_wei"):
            out[key] = str(out[key])
        return out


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
        self.api = api
        self.account = Web3.to_checksum_address(account)
        self.trader = self.account.lower()
        self.params = params
        self.fee_bps = fee_bps
        self.salt = salt
        self.sim = registry.contract("MockSIM")
        self.harvest = registry.contract("CitrusHarvestToken")
        self.spot = registry.contract("CitrusSpotSettlement")
        self.hal = registry.contract("HalBuyer")
        self.feed = registry.contract("CitrusPriceFeed")
        self.clock = registry.contract("SimClock")
        self._fills_after: str | None = None  # every fill up to this cursor is settled or busted
        self._signed_in = False

    # ------------------------------------------------------------------ safety

    def check(self) -> None:
        if self.registry.deployment.chain_id != ANVIL_CHAIN_ID or self.w3.eth.chain_id != ANVIL_CHAIN_ID:
            raise BotError("the market maker only runs on a local Anvil chain (31337)")
        unlocked = {a.lower() for a in self.w3.eth.accounts}
        if self.trader not in unlocked:
            raise BotError(f"{self.account} is not an unlocked account of this node")

    # ------------------------------------------------------------------ setup

    def setup(self, capital_wei: int, admin: str) -> list[str]:
        """Approvals and capital, as transactions only where something is missing. Returns what was
        done. The capital is topped up by the scenario admin's `mint` (reason "market maker")."""
        self.check()
        done: list[str] = []
        spot, hal = self.spot.address, self.hal.address
        if call(self.w3, self.sim.functions.allowance(self.account, spot)) != UNLIMITED:
            send_checked(self.w3, self.sim.functions.approve(spot, UNLIMITED), self.account)
            done.append("SIM approval for the exchange (unlimited)")
        for name, operator in (("the exchange", spot), ("the Hal", hal)):
            if not call(self.w3, self.harvest.functions.isApprovedForAll(self.account, operator)):
                send_checked(self.w3, self.harvest.functions.setApprovalForAll(operator, True), self.account)
                done.append(f"harvest token approval for {name}")
        balance = int(call(self.w3, self.sim.functions.balanceOf(self.account)))
        if balance < capital_wei:
            fn = self.sim.functions.mint(self.account, capital_wei - balance, MINT_REASON)
            send_checked(self.w3, fn, Web3.to_checksum_address(admin))
            done.append(f"minted {(capital_wei - balance) / 10**18:,.2f} SIM of capital")
        return done

    # ------------------------------------------------------------------ reading

    def snapshot(self) -> Snapshot:
        day = int(self.api.get("/clock")["day"])
        lots_raw = [lot for lot in self.api.get_pages("/lots") if lot["status"] == "Active"]
        portfolio = self.api.get(f"/accounts/{self.trader}/portfolio")
        # Holdings: the smaller of the indexed and the chain balance. The API checks orders against
        # the indexed one; the chain is ahead of it right after the bot's own Hal sale.
        held = {
            int(h["lot_id"]): min(
                int(h["balance"]),
                int(call(self.w3, self.harvest.functions.balanceOf(self.account, int(h["lot_id"])))),
            )
            for h in portfolio["lots"]
        }
        sim_balance = min(
            int(portfolio["sim_balance"]), int(call(self.w3, self.sim.functions.balanceOf(self.account)))
        )
        orders = self.api.get("/exchange/orders", trader=self.trader, state="open")
        pending = self._pending_fills()

        lots: list[LotView] = []
        for raw in lots_raw:
            lot_id = int(raw["lot_id"])
            book = self.api.get_optional(f"/exchange/books/{lot_id}", depth=BOOK_DEPTH)
            lots.append(
                LotView(
                    lot_id=lot_id,
                    crop_id=int(raw["crop_id"]),
                    grade=int(raw["grade"]),
                    expiry_day=int(raw["expiry_day"]),
                    book_open=bool(book and book["open"]),
                    bids=_levels(book["bids"]) if book else (),
                    asks=_levels(book["asks"]) if book else (),
                    inventory_g=held.get(lot_id, 0),
                )
            )
        products = sorted({(lot.crop_id, lot.grade) for lot in lots})
        hal: dict[tuple[int, int], HalProduct] = {}
        feed: dict[tuple[int, int], int] = {}
        for crop, grade in products:
            ref, limit, slope = call(self.w3, self.hal.functions.product(crop, grade))
            if int(limit) > 0:
                room = int(call(self.w3, self.hal.functions.remainingToday(crop, grade)))
                hal[(crop, grade)] = HalProduct(int(ref), int(limit), int(slope), int(limit) - room)
            if call(self.w3, self.feed.functions.isFresh(crop, grade)):
                feed[(crop, grade)] = int(call(self.w3, self.feed.functions.latest(crop, grade))[0])
        return Snapshot(
            day=day,
            fee_bps=self.fee_bps,
            sim_balance=sim_balance,
            sim_allowance=int(call(self.w3, self.sim.functions.allowance(self.account, self.spot.address))),
            hal_budget=int(call(self.w3, self.hal.functions.budget())),
            hal=hal,
            lots=tuple(lots),
            orders=tuple(
                OwnOrder(
                    o["order_hash"],
                    int(o["lot_id"]),
                    int(o["side"]),
                    int(o["price_per_gram"]),
                    int(o["remaining"]),
                    int(o["valid_until_day"]),
                )
                for o in orders
                if int(o["remaining"]) > 0
            ),
            pending=pending,
            feed=feed,
        )

    def _pending_fills(self) -> tuple[PendingFill, ...]:
        """The bot's unsettled fills, as `checks.check_order` counts them. Fills before the first
        unfinished one are not read again."""
        rows = self.api.get_pages("/exchange/fills", after=self._fills_after, trader=self.trader)
        out: list[PendingFill] = []
        finished_until = self._fills_after
        for f in rows:
            if f["status"] not in PENDING:
                if not out:
                    finished_until = str(f["fill_id"])
                continue
            amount, price = int(f["amount"]), int(f["price_per_gram"])
            if f["buyer"] == self.trader:
                fee = int(f["fee_preview"]) if int(f["maker_side"]) == SELL else 0
                out.append(PendingFill(int(f["lot_id"]), BUY, amount, amount * price + fee))
            else:
                out.append(PendingFill(int(f["lot_id"]), SELL, amount, 0))
        self._fills_after = finished_until
        return tuple(out)

    # ------------------------------------------------------------------ acting

    def run_once(self) -> RoundReport:
        self.check()
        snap = self.snapshot()
        decided = plan(snap, self.params)
        report = RoundReport(
            day=snap.day,
            lots=len(snap.lots),
            kept=len(decided.keep),
            position_g=decided.position_g,
            budget_wei=decided.budget,
            commitment_wei=decided.buy_commitment,
            notes=list(decided.notes),
        )
        self._apply(decided, report)
        return report

    def _apply(self, decided: Plan, report: RoundReport) -> None:
        for order_hash in decided.cancel:
            try:
                self._cancel(order_hash)
                report.cancelled += 1
            except ApiRefused as exc:
                # Filled or expired in the meantime: it is gone either way.
                log.info("cancel %s refused: %s", order_hash[:10], exc)
                report.rejected.append(f"cancel:{exc.code}")
        if decided.place:
            epoch = int(call(self.w3, self.spot.functions.epoch(self.account)))
            for quote in decided.place:
                try:
                    self._place(quote, epoch)
                    report.placed += 1
                except ApiRefused as exc:
                    log.warning("order %s refused: %s", _describe(quote), exc)
                    report.rejected.append(exc.code)
        for sale in decided.hal_sales:
            fn = self.hal.functions.sellToHal(sale.lot_id, sale.grams, sale.min_price_per_gram)
            try:
                send_checked(self.w3, fn, self.account)
            except (TxReverted, RpcError) as exc:
                log.warning("Hal sale of lot %s refused: %s", sale.lot_id, exc)
                report.rejected.append(f"hal:{getattr(exc, 'error', '') or 'reverted'}")
                continue
            report.hal_sold_g += sale.grams
            report.hal_paid_wei += sale.expected_total

    def _place(self, quote: Quote, epoch: int) -> None:
        order = Order(
            trader=self.trader,
            side=quote.side,
            lot_id=quote.lot_id,
            amount=quote.amount,
            price_per_gram=quote.price_per_gram,
            valid_until_day=quote.valid_until_day,
            epoch=epoch,
            salt=self.salt(),
            post_only=True,
        )
        signature = sign_order(self.w3, order, self.spot.address)
        message = order.message()
        message["trader"] = self.trader
        self.api.post("/exchange/orders", {"order": message, "signature": "0x" + signature.hex()})

    def _cancel(self, order_hash: str) -> None:
        if not self._signed_in:
            self.sign_in()
        try:
            self.api.post(f"/exchange/orders/{order_hash}/cancel")
        except ApiRefused as exc:
            if exc.status != 401:
                raise
            self.sign_in()  # the session expired
            self.api.post(f"/exchange/orders/{order_hash}/cancel")

    def sign_in(self) -> None:
        """SIWE with the unlocked account (`personal_sign`); the API keeps the session cookie."""
        issued = self.api.get("/auth/nonce")
        now = utcnow()
        message = SiweMessage(
            domain=issued["domain"],
            address=self.account,
            uri=issued["uri"],
            chain_id=int(issued["chain_id"]),
            nonce=issued["nonce"],
            issued_at=now,
            statement="Citrus market maker (local simulation bot)",
            expiration_time=now + timedelta(hours=12),
        ).to_text()
        signature = rpc(self.w3, "personal_sign", ["0x" + message.encode().hex(), self.account])
        self.api.post("/auth/verify", {"message": message, "signature": signature})
        self._signed_in = True

    def cancel_all(self) -> int:
        """Cancels every open order of the bot in the engine; returns how many."""
        self.check()
        orders = self.api.get("/exchange/orders", trader=self.trader, state="open")
        for o in orders:
            self._cancel(o["order_hash"])
        return len(orders)

    def cancel_all_on_chain(self) -> str:
        """`incrementEpoch`: every order signed so far is void on chain (the bridge tells the engine)."""
        self.check()
        return send_checked(self.w3, self.spot.functions.incrementEpoch(), self.account)


def _levels(raw: list[dict[str, Any]]) -> tuple[Level, ...]:
    return tuple(Level(int(lv["price_per_gram"]), int(lv["grams"])) for lv in raw)


def _describe(q: Quote) -> str:
    side = "bid" if q.side == BUY else "ask"
    return f"lot {q.lot_id} {side} L{q.level} {q.amount} g @ {q.price_per_gram}"


# ---------------------------------------------------------------------------- following


@contextmanager
def bot_lock(db: Engine, chain_id: int) -> Iterator[None]:
    """One market maker per chain and database (a PostgreSQL session advisory lock)."""
    if db.dialect.name != "postgresql":
        yield
        return
    key = {"ns": LOCK_NAMESPACE, "key": chain_id}
    with db.connect() as conn:
        got = conn.execute(text("SELECT pg_try_advisory_lock(:ns, :key)"), key).scalar()
        conn.commit()
        if not got:
            raise BotError("another market maker is running on this chain")
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:ns, :key)"), key)
            conn.commit()


def follow(
    runner: MarketMakerRunner,
    interval: float,
    *,
    on_round: Callable[[RoundReport], None] = lambda r: log.info("%s", r),
    sleep: Callable[[float], None] = time.sleep,
    max_rounds: int | None = None,
) -> None:
    """Runs rounds until stopped. An unavailable API or engine skips the round; a node error too
    (Anvil restarting); a wrong chain or account stops the bot."""
    rounds = 0
    while max_rounds is None or rounds < max_rounds:
        rounds += 1
        try:
            on_round(runner.run_once())
        except (ApiUnavailable, RpcError, requests.RequestException) as exc:
            log.warning("round skipped: %s", exc)
        sleep(interval)
