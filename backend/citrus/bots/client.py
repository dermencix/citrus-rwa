"""A bot's hands (M7.6): the API client and the account that places, cancels and sells.

A bot is a local actor tool like the price feeder and `citrus settle`: it only runs on Anvil
(31337), uses one unlocked Anvil account and holds no key. It is an ordinary exchange user with no
privilege anywhere: orders are signed (`eth_signTypedData_v4`) and sent to the API, which checks
them like anyone's; cancels go through the API after a SIWE sign-in (`personal_sign`); a sale to
the Hal is an ordinary `sellToHal` transaction.
"""

import hashlib
import logging
import secrets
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
from citrus.bots.common import Actions, Quote, side_name
from citrus.chain.actor import TxReverted, send_checked
from citrus.chain.registry import Registry, RpcError, call, rpc
from citrus.exchange.order import Order, sign_order

log = logging.getLogger("citrus.bots")

ANVIL_CHAIN_ID = 31337
UNLIMITED = 2**256 - 1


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
    """The few API calls a bot makes, over one HTTP session (it keeps the bot's SIWE cookie)."""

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


# ---------------------------------------------------------------------------- a round's report


@dataclass
class RoundReport:
    bot: str = ""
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
        parts = [f"{self.bot}" if self.bot else "", f"day {self.day}", f"{self.lots} lot(s)"]
        parts += [f"placed {self.placed}", f"cancelled {self.cancelled}", f"kept {self.kept}"]
        parts.append(f"position {self.position_g / 1000:g} kg")
        parts.append(f"capital {self.commitment_wei / 10**18:,.2f}/{self.budget_wei / 10**18:,.2f} SIM")
        if self.hal_sold_g:
            parts.append(
                f"sold to the Hal {self.hal_sold_g / 1000:g} kg for {self.hal_paid_wei / 10**18:,.2f} SIM"
            )
        if self.rejected:
            parts.append(f"rejected {', '.join(self.rejected)}")
        return " | ".join(p for p in parts if p)

    def to_json(self) -> dict[str, Any]:
        out = asdict(self)
        for key in ("hal_paid_wei", "budget_wei", "commitment_wei"):
            out[key] = str(out[key])
        return out


# ---------------------------------------------------------------------------- the account


class BotAccount:
    def __init__(
        self,
        registry: Registry,
        api: ApiClient,
        account: str,
        *,
        statement: str = "Citrus exchange bot (local simulation)",
        salt: Callable[[], int] = lambda: secrets.randbits(256),
    ) -> None:
        self.registry = registry
        self.w3 = registry.w3
        self.api = api
        self.account = Web3.to_checksum_address(account)
        self.trader = self.account.lower()
        self.statement = statement
        self.salt = salt
        self.sim = registry.contract("MockSIM")
        self.harvest = registry.contract("CitrusHarvestToken")
        self.spot = registry.contract("CitrusSpotSettlement")
        self.hal = registry.contract("HalBuyer")
        self._signed_in = False

    # ------------------------------------------------------------------ safety

    def check(self) -> None:
        if self.registry.deployment.chain_id != ANVIL_CHAIN_ID or self.w3.eth.chain_id != ANVIL_CHAIN_ID:
            raise BotError("bots only run on a local Anvil chain (31337)")
        unlocked = {a.lower() for a in self.w3.eth.accounts}
        if self.trader not in unlocked:
            raise BotError(f"{self.account} is not an unlocked account of this node")

    # ------------------------------------------------------------------ setup

    def setup(self, capital_wei: int, admin: str, reason: str, *, hal: bool = True) -> list[str]:
        """Approvals and capital, as transactions only where something is missing. Returns what was
        done. The capital is topped up by the scenario admin's `mint` with `reason`."""
        self.check()
        done: list[str] = []
        spot = self.spot.address
        if call(self.w3, self.sim.functions.allowance(self.account, spot)) != UNLIMITED:
            send_checked(self.w3, self.sim.functions.approve(spot, UNLIMITED), self.account)
            done.append("SIM approval for the exchange (unlimited)")
        operators = [("the exchange", spot)] + ([("the Hal", self.hal.address)] if hal else [])
        for name, operator in operators:
            if not call(self.w3, self.harvest.functions.isApprovedForAll(self.account, operator)):
                send_checked(self.w3, self.harvest.functions.setApprovalForAll(operator, True), self.account)
                done.append(f"harvest token approval for {name}")
        balance = int(call(self.w3, self.sim.functions.balanceOf(self.account)))
        if balance < capital_wei:
            fn = self.sim.functions.mint(self.account, capital_wei - balance, reason)
            send_checked(self.w3, fn, Web3.to_checksum_address(admin))
            done.append(f"minted {(capital_wei - balance) / 10**18:,.2f} SIM of capital")
        return done

    # ------------------------------------------------------------------ acting

    def apply(self, actions: Actions, report: RoundReport) -> None:
        """Cancels, then places, then sells to the Hal. A refusal is reported and does not stop the
        round."""
        for order_hash in actions.cancel:
            try:
                self.cancel(order_hash)
                report.cancelled += 1
            except ApiRefused as exc:
                # Filled or expired in the meantime: it is gone either way.
                log.info("%s: cancel %s refused: %s", self.trader[:10], order_hash[:10], exc)
                report.rejected.append(f"cancel:{exc.code}")
        if actions.place:
            epoch = int(call(self.w3, self.spot.functions.epoch(self.account)))
            for quote in actions.place:
                try:
                    self.place(quote, epoch)
                    report.placed += 1
                except ApiRefused as exc:
                    log.warning("%s: order %s refused: %s", self.trader[:10], describe(quote), exc)
                    report.rejected.append(exc.code)
        for sale in actions.hal_sales:
            fn = self.hal.functions.sellToHal(sale.lot_id, sale.grams, sale.min_price_per_gram)
            try:
                send_checked(self.w3, fn, self.account)
            except (TxReverted, RpcError) as exc:
                log.warning("%s: Hal sale of lot %s refused: %s", self.trader[:10], sale.lot_id, exc)
                report.rejected.append(f"hal:{getattr(exc, 'error', '') or 'reverted'}")
                continue
            report.hal_sold_g += sale.grams
            report.hal_paid_wei += sale.expected_total

    def place(self, quote: Quote, epoch: int) -> str:
        order = Order(
            trader=self.trader,
            side=quote.side,
            lot_id=quote.lot_id,
            amount=quote.amount,
            price_per_gram=quote.price_per_gram,
            valid_until_day=quote.valid_until_day,
            epoch=epoch,
            salt=self.salt(),
            post_only=quote.post_only,
        )
        signature = sign_order(self.w3, order, self.spot.address)
        message = order.message()
        message["trader"] = self.trader
        placed = self.api.post("/exchange/orders", {"order": message, "signature": "0x" + signature.hex()})
        return str(placed["order_hash"]) if isinstance(placed, dict) and "order_hash" in placed else ""

    def cancel(self, order_hash: str) -> None:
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
            statement=self.statement,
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
            self.cancel(o["order_hash"])
        return len(orders)

    def cancel_all_on_chain(self) -> str:
        """`incrementEpoch`: every order signed so far is void on chain (the bridge tells the engine)."""
        self.check()
        return send_checked(self.w3, self.spot.functions.incrementEpoch(), self.account)


def describe(q: Quote) -> str:
    kind = "post-only" if q.post_only else "limit"
    return f"lot {q.lot_id} {side_name(q.side)} L{q.level} {kind} {q.amount} g @ {q.price_per_gram}"


# ---------------------------------------------------------------------------- one bot per account


def _lock_key(chain_id: int, account: str) -> int:
    digest = hashlib.sha256(f"citrus-bot:{chain_id}:{account.lower()}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@contextmanager
def bot_lock(db: Engine, chain_id: int, account: str) -> Iterator[None]:
    """One running bot per account, chain and database (a PostgreSQL session advisory lock)."""
    if db.dialect.name != "postgresql":
        yield
        return
    key = {"key": _lock_key(chain_id, account)}
    with db.connect() as conn:
        got = conn.execute(text("SELECT pg_try_advisory_lock(:key)"), key).scalar()
        conn.commit()
        if not got:
            raise BotError(f"another bot is running with {account}")
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:key)"), key)
            conn.commit()
