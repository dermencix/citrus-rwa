"""The market maker runner without a chain (M7.6.1): the API client, the round's order of actions
and its failure handling. The real chain, engine and API are in tests/integration/test_market_maker.py."""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from web3 import Web3

from citrus.bots import runner as runner_mod
from citrus.bots.market_maker import HalSale, Plan, Quote
from citrus.bots.params import MarketMakerParams
from citrus.bots.runner import (
    ApiClient,
    ApiRefused,
    ApiUnavailable,
    BotError,
    MarketMakerRunner,
    RoundReport,
    follow,
)
from citrus.exchange.order import BUY, SELL

MM = Web3.to_checksum_address("0x8626f6940e2eb28930efb4cef49b2d1f2c9c1199")


@dataclass
class FakeResponse:
    status_code: int
    body: Any
    headers: dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        return self.body

    @property
    def text(self) -> str:
        return str(self.body)


class FakeHttp:
    """Answers by (method, path); records every request."""

    def __init__(self, routes: dict[tuple[str, str], list[FakeResponse]]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        queue = self.routes[(method, url)]
        return queue.pop(0) if len(queue) > 1 else queue[0]


# ---------------------------------------------------------------------------- the API client


def test_pages_are_followed_by_cursor() -> None:
    http = FakeHttp(
        {
            ("GET", "/lots"): [
                FakeResponse(200, [{"lot_id": 1}], {"X-Next-Cursor": "1"}),
                FakeResponse(200, [{"lot_id": 2}]),
            ]
        }
    )
    rows = ApiClient("", http=http).get_pages("/lots")
    assert rows == [{"lot_id": 1}, {"lot_id": 2}]
    assert [c[2]["params"] for c in http.calls] == [{"limit": 1000}, {"limit": 1000, "after": "1"}]


def test_refusals_carry_the_api_code() -> None:
    http = FakeHttp(
        {
            ("POST", "/exchange/orders"): [
                FakeResponse(422, {"detail": {"code": "insufficient_sim", "message": "no"}})
            ],
            ("GET", "/exchange/books/9"): [FakeResponse(404, {"detail": "no book for this lot"})],
            ("GET", "/clock"): [FakeResponse(503, "engine down")],
        }
    )
    api = ApiClient("", http=http)
    with pytest.raises(ApiRefused) as refused:
        api.post("/exchange/orders", {})
    assert (refused.value.status, refused.value.code) == (422, "insufficient_sim")
    assert api.get_optional("/exchange/books/9") is None
    with pytest.raises(ApiUnavailable):
        api.get("/clock")


# ---------------------------------------------------------------------------- the round


def bare_runner(monkeypatch: pytest.MonkeyPatch) -> MarketMakerRunner:
    """A runner whose chain calls are stubbed: the epoch is 3, transactions succeed."""
    r = object.__new__(MarketMakerRunner)
    r.trader = MM.lower()
    r.account = MM
    r.w3 = SimpleNamespace()  # type: ignore[assignment]
    fn = SimpleNamespace(epoch=lambda _a: "epoch", sellToHal=lambda *a: ("sellToHal", a))  # pyright: ignore[reportUnknownLambdaType]
    r.spot = SimpleNamespace(functions=fn)  # type: ignore[assignment]
    r.hal = SimpleNamespace(functions=fn)  # type: ignore[assignment]
    r._signed_in = False  # pyright: ignore[reportPrivateUsage]
    r.params = MarketMakerParams()
    monkeypatch.setattr(runner_mod, "call", lambda _w3, _fn: 3)
    return r


def a_plan(**kw: Any) -> Plan:
    base: dict[str, Any] = {
        "cancel": (),
        "place": (),
        "keep": (),
        "hal_sales": (),
        "notes": (),
        "budget": 0,
        "buy_commitment": 0,
        "position_g": 0,
    }
    return Plan(**{**base, **kw})


def test_cancels_go_before_placements_and_refusals_do_not_stop_the_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = bare_runner(monkeypatch)
    log: list[str] = []

    def cancel(h: str) -> None:
        log.append(f"cancel {h}")
        if h == "0xgone":
            raise ApiRefused(409, "not_open", "already filled")

    def place(q: Quote, epoch: int) -> None:
        log.append(f"place L{q.level} epoch {epoch}")
        if q.level == 0:
            raise ApiRefused(422, "insufficient_sim", "")

    r._cancel = cancel  # type: ignore[method-assign]
    r._place = place  # type: ignore[method-assign]
    sent: list[Any] = []
    monkeypatch.setattr(
        runner_mod, "send_checked", lambda _w3, fn, sender: sent.append((fn, sender)) or "0xtx"
    )
    decided = a_plan(
        cancel=("0xold", "0xgone"),
        place=(Quote(1, BUY, 0, 10**16, 20_000, 11), Quote(1, SELL, 1, 2 * 10**16, 20_000, 11)),
        hal_sales=(HalSale(2, 5_000, 10**15, 6 * 10**19),),
    )
    report = RoundReport()
    r._apply(decided, report)  # pyright: ignore[reportPrivateUsage]
    assert log == ["cancel 0xold", "cancel 0xgone", "place L0 epoch 3", "place L1 epoch 3"]
    assert (report.cancelled, report.placed) == (1, 1)
    assert report.rejected == ["cancel:not_open", "insufficient_sim"]
    assert sent == [(("sellToHal", (2, 5_000, 10**15)), MM)]
    assert (report.hal_sold_g, report.hal_paid_wei) == (5_000, 6 * 10**19)


def test_a_reverted_hal_sale_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    r = bare_runner(monkeypatch)

    def revert(*_a: Any) -> str:
        raise runner_mod.TxReverted("sellToHal reverted (DailyLimitExceeded)", error="DailyLimitExceeded")

    monkeypatch.setattr(runner_mod, "send_checked", revert)
    report = RoundReport()
    r._apply(a_plan(hal_sales=(HalSale(2, 5_000, 1, 1),)), report)  # pyright: ignore[reportPrivateUsage]
    assert report.rejected == ["hal:DailyLimitExceeded"] and report.hal_sold_g == 0


def test_an_expired_session_signs_in_again(monkeypatch: pytest.MonkeyPatch) -> None:
    r = bare_runner(monkeypatch)
    sign_ins: list[int] = []
    posts: list[str] = []

    def sign_in() -> None:
        sign_ins.append(1)
        r._signed_in = True  # pyright: ignore[reportPrivateUsage]

    answers = [ApiRefused(401, "http_error", "not signed in"), None]

    def post(path: str, body: Any = None) -> None:
        posts.append(path)
        answer = answers.pop(0)
        if answer is not None:
            raise answer

    r.sign_in = sign_in  # type: ignore[method-assign]
    r.api = SimpleNamespace(post=post)  # type: ignore[assignment]
    r._cancel("0xabc")  # pyright: ignore[reportPrivateUsage]
    assert len(sign_ins) == 2 and posts == ["/exchange/orders/0xabc/cancel"] * 2


def test_pending_fills_are_counted_like_the_api_and_finished_ones_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r = bare_runner(monkeypatch)
    seen_after: list[str | None] = []
    fills = [
        {
            "fill_id": 1,
            "status": "settled",
            "lot_id": 1,
            "buyer": MM.lower(),
            "seller": "0x1",
            "maker_side": 0,
            "amount": 1,
            "price_per_gram": "5",
            "fee_preview": "0",
        },
        {
            "fill_id": 2,
            "status": "matched",
            "lot_id": 1,
            "buyer": MM.lower(),
            "seller": "0x1",
            "maker_side": 0,
            "amount": 1000,
            "price_per_gram": "7",
            "fee_preview": "70",
        },
        {
            "fill_id": 3,
            "status": "busted",
            "lot_id": 1,
            "buyer": "0x1",
            "seller": MM.lower(),
            "maker_side": 1,
            "amount": 9,
            "price_per_gram": "7",
            "fee_preview": "0",
        },
        {
            "fill_id": 4,
            "status": "sending",
            "lot_id": 2,
            "buyer": "0x1",
            "seller": MM.lower(),
            "maker_side": 1,
            "amount": 2000,
            "price_per_gram": "7",
            "fee_preview": "140",
        },
        {
            "fill_id": 5,
            "status": "matched",
            "lot_id": 2,
            "buyer": MM.lower(),
            "seller": "0x1",
            "maker_side": 1,
            "amount": 10,
            "price_per_gram": "3",
            "fee_preview": "1",
        },
    ]

    def get_pages(path: str, after: str | None = None, **_p: Any) -> list[Any]:
        seen_after.append(after)
        return [f for f in fills if after is None or f["fill_id"] > int(after)]

    r.api = SimpleNamespace(get_pages=get_pages)  # type: ignore[assignment]
    r._fills_after = None  # pyright: ignore[reportPrivateUsage]
    pending = r._pending_fills()  # pyright: ignore[reportPrivateUsage]
    # A maker buy pays its value; a taker buy (maker_side = sell) also the fee; sells tie up no SIM.
    assert [(p.lot_id, p.side, p.amount, p.cost) for p in pending] == [
        (1, BUY, 1000, 7000),
        (2, SELL, 2000, 0),
        (2, BUY, 10, 31),
    ]
    r._pending_fills()  # pyright: ignore[reportPrivateUsage]
    assert seen_after == [None, "1"]  # fill 1 is final and before every open one


def test_only_anvil(monkeypatch: pytest.MonkeyPatch) -> None:
    r = object.__new__(MarketMakerRunner)
    r.registry = SimpleNamespace(deployment=SimpleNamespace(chain_id=1))  # type: ignore[assignment]
    r.w3 = SimpleNamespace(eth=SimpleNamespace(chain_id=1, accounts=[MM]))  # type: ignore[assignment]
    r.trader, r.account = MM.lower(), MM
    with pytest.raises(BotError, match="31337"):
        r.check()
    r.registry = SimpleNamespace(deployment=SimpleNamespace(chain_id=31337))  # type: ignore[assignment]
    r.w3 = SimpleNamespace(eth=SimpleNamespace(chain_id=31337, accounts=["0x" + "11" * 20]))  # type: ignore[assignment]
    with pytest.raises(BotError, match="not an unlocked account"):
        r.check()


def test_follow_skips_rounds_while_the_api_is_down() -> None:
    reports: list[RoundReport] = []
    outcomes: list[Any] = [
        ApiUnavailable("down"),
        RoundReport(day=4),
        ApiUnavailable("again"),
        RoundReport(day=5),
    ]

    def run_once() -> RoundReport:
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    fake = SimpleNamespace(run_once=run_once)
    follow(fake, 0, on_round=reports.append, sleep=lambda _s: None, max_rounds=4)  # type: ignore[arg-type]
    assert [r.day for r in reports] == [4, 5]


def test_a_wrong_chain_stops_follow() -> None:
    def run_once() -> RoundReport:
        raise BotError("the market maker only runs on a local Anvil chain (31337)")

    with pytest.raises(BotError):
        follow(SimpleNamespace(run_once=run_once), 0, sleep=lambda _s: None, max_rounds=2)  # type: ignore[arg-type]


def test_round_report_reads() -> None:
    r = RoundReport(
        day=7,
        lots=2,
        placed=3,
        cancelled=1,
        kept=2,
        position_g=5_000,
        budget_wei=10**22,
        commitment_wei=5 * 10**20,
    )
    assert (
        str(r)
        == "day 7 · 2 lot(s) · placed 3 · cancelled 1 · kept 2 · position 5 kg · capital 500.00/10,000.00 SIM"
    )
    assert r.to_json()["budget_wei"] == str(10**22)
