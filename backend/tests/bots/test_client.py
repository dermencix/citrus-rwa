"""The bots' I/O without a chain (M7.6): the API client, the account's round (order of actions,
refusals, sessions), the account reader's fill bookkeeping, the fleet config and `follow`. The real
chain, engine and API are in tests/integration/test_market_maker.py and test_trader_bots.py."""

from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from web3 import Web3

from citrus.bots import client as client_mod
from citrus.bots.client import ApiClient, ApiRefused, ApiUnavailable, BotAccount, BotError, RoundReport
from citrus.bots.common import Actions, HalSale, Quote
from citrus.bots.fleet import follow, load_config, make_strategy, only, parse_config
from citrus.bots.reader import AccountReader, FillCursor
from citrus.config import REPO_ROOT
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


# ---------------------------------------------------------------------------- the account's round


def bare_account(monkeypatch: pytest.MonkeyPatch) -> BotAccount:
    """An account whose chain calls are stubbed: the epoch is 3, transactions succeed."""
    a = object.__new__(BotAccount)
    a.trader = MM.lower()
    a.account = MM
    a.w3 = SimpleNamespace()  # type: ignore[assignment]
    fn = SimpleNamespace(epoch=lambda _a: "epoch", sellToHal=lambda *x: ("sellToHal", x))  # pyright: ignore[reportUnknownLambdaType]
    a.spot = SimpleNamespace(functions=fn)  # type: ignore[assignment]
    a.hal = SimpleNamespace(functions=fn)  # type: ignore[assignment]
    a._signed_in = False  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(client_mod, "call", lambda _w3, _fn: 3)
    return a


def test_cancels_go_before_placements_and_refusals_do_not_stop_the_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = bare_account(monkeypatch)
    log: list[str] = []

    def cancel(h: str) -> None:
        log.append(f"cancel {h}")
        if h == "0xgone":
            raise ApiRefused(409, "not_open", "already filled")

    def place(q: Quote, epoch: int) -> str:
        log.append(f"place L{q.level} epoch {epoch} {'post-only' if q.post_only else 'limit'}")
        if q.level == 0:
            raise ApiRefused(422, "insufficient_sim", "")
        return "0xnew"

    a.cancel = cancel  # type: ignore[method-assign]
    a.place = place  # type: ignore[method-assign]
    sent: list[Any] = []
    monkeypatch.setattr(
        client_mod, "send_checked", lambda _w3, fn, sender: sent.append((fn, sender)) or "0xtx"
    )
    actions = Actions(
        cancel=("0xold", "0xgone"),
        place=(Quote(1, BUY, 0, 10**16, 20_000, 11), Quote(1, SELL, 1, 2 * 10**16, 20_000, 11, False)),
        hal_sales=(HalSale(2, 5_000, 10**15, 6 * 10**19),),
    )
    report = RoundReport()
    a.apply(actions, report)
    assert log == [
        "cancel 0xold",
        "cancel 0xgone",
        "place L0 epoch 3 post-only",
        "place L1 epoch 3 limit",
    ]
    assert (report.cancelled, report.placed) == (1, 1)
    assert report.rejected == ["cancel:not_open", "insufficient_sim"]
    assert sent == [(("sellToHal", (2, 5_000, 10**15)), MM)]
    assert (report.hal_sold_g, report.hal_paid_wei) == (5_000, 6 * 10**19)


def test_a_reverted_hal_sale_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    a = bare_account(monkeypatch)

    def revert(*_a: Any) -> str:
        raise client_mod.TxReverted("sellToHal reverted (DailyLimitExceeded)", error="DailyLimitExceeded")

    monkeypatch.setattr(client_mod, "send_checked", revert)
    report = RoundReport()
    a.apply(Actions(hal_sales=(HalSale(2, 5_000, 1, 1),)), report)
    assert report.rejected == ["hal:DailyLimitExceeded"] and report.hal_sold_g == 0


def test_an_expired_session_signs_in_again(monkeypatch: pytest.MonkeyPatch) -> None:
    a = bare_account(monkeypatch)
    sign_ins: list[int] = []
    posts: list[str] = []

    def sign_in() -> None:
        sign_ins.append(1)
        a._signed_in = True  # pyright: ignore[reportPrivateUsage]

    answers = [ApiRefused(401, "http_error", "not signed in"), None]

    def post(path: str, body: Any = None) -> None:
        posts.append(path)
        answer = answers.pop(0)
        if answer is not None:
            raise answer

    a.sign_in = sign_in  # type: ignore[method-assign]
    a.api = SimpleNamespace(post=post)  # type: ignore[assignment]
    a.cancel("0xabc")
    assert len(sign_ins) == 2 and posts == ["/exchange/orders/0xabc/cancel"] * 2


def test_only_anvil() -> None:
    a = object.__new__(BotAccount)
    a.registry = SimpleNamespace(deployment=SimpleNamespace(chain_id=1))  # type: ignore[assignment]
    a.w3 = SimpleNamespace(eth=SimpleNamespace(chain_id=1, accounts=[MM]))  # type: ignore[assignment]
    a.trader, a.account = MM.lower(), MM
    with pytest.raises(BotError, match="31337"):
        a.check()
    a.registry = SimpleNamespace(deployment=SimpleNamespace(chain_id=31337))  # type: ignore[assignment]
    a.w3 = SimpleNamespace(eth=SimpleNamespace(chain_id=31337, accounts=["0x" + "11" * 20]))  # type: ignore[assignment]
    with pytest.raises(BotError, match="not an unlocked account"):
        a.check()


# ---------------------------------------------------------------------------- the account reader


def fill(
    fill_id: int,
    status: str,
    lot: int,
    buyer: str,
    seller: str,
    maker_side: int,
    amount: int,
    price: int,
    fee: int,
) -> dict[str, Any]:
    return {
        "fill_id": fill_id,
        "status": status,
        "lot_id": lot,
        "buyer": buyer,
        "seller": seller,
        "maker_side": maker_side,
        "amount": amount,
        "price_per_gram": str(price),
        "fee_preview": str(fee),
    }


def test_pending_fills_are_counted_like_the_api_and_finished_ones_read_once() -> None:
    me = MM.lower()
    fills = [
        fill(1, "settled", 1, me, "0x1", BUY, 1_000, 5, 0),
        fill(2, "matched", 1, me, "0x1", BUY, 1_000, 7, 70),
        fill(3, "busted", 1, "0x1", me, SELL, 9, 7, 0),
        fill(4, "sending", 2, "0x1", me, SELL, 2_000, 7, 140),
        fill(5, "matched", 2, me, "0x1", SELL, 10, 3, 1),
    ]
    seen_after: list[str | None] = []

    def get_pages(path: str, after: str | None = None, **_p: Any) -> list[Any]:
        seen_after.append(after)
        return [f for f in fills if after is None or f["fill_id"] > int(after)]

    api = SimpleNamespace(get_pages=get_pages)
    reader = object.__new__(AccountReader)
    reader.trader = me
    reader._bought = {}  # pyright: ignore[reportPrivateUsage]
    cursor = FillCursor()
    finished, pending = cursor.read(api, trader=me)  # type: ignore[arg-type]
    reader.absorb(finished)
    # A maker buy pays its value; a taker buy (maker side = sell) also the fee; sells tie up no SIM.
    assert [(p.lot_id, p.side, p.amount, p.cost) for p in map(reader.pending, pending)] == [
        (1, BUY, 1_000, 7_000),
        (2, SELL, 2_000, 0),
        (2, BUY, 10, 31),
    ]
    assert [f["fill_id"] for f in finished] == [1]  # 3 is final but after a pending fill
    assert reader.cost_basis() == {1: 5}
    # Fill 2 settles: next time it and the busted 3 are read once, and the average price moves.
    fills[1]["status"] = "settled"
    finished, _ = cursor.read(api, trader=me)  # type: ignore[arg-type]
    reader.absorb(finished)
    assert [f["fill_id"] for f in finished] == [2, 3]
    assert reader.cost_basis() == {1: 6}  # (1000*5 + 1000*7) / 2000
    assert seen_after == [None, "1"]


def test_the_pure_reading_rules_the_terminal_shares() -> None:
    """M8.6: the API's view of the market (`api/market_view.py`) uses these same rules."""
    from citrus.bots.reader import forecast_change_bps, history_from, settled_prices

    # What a fill cursor has read: settled prices up to the first unfinished fill.
    fills = [
        {"fill_id": 3, "status": "settled", "price_per_gram": 30},
        {"fill_id": 1, "status": "settled", "price_per_gram": 10},
        {"fill_id": 2, "status": "busted", "price_per_gram": 20},
        {"fill_id": 4, "status": "matched", "price_per_gram": 40},
        {"fill_id": 5, "status": "settled", "price_per_gram": 50},
    ]
    assert settled_prices(fills) == (10, 30)
    assert settled_prices(fills, kept=1) == (30,)
    # The last report of a day wins; other products are left out.
    recent = [
        {"crop_id": 1, "grade": 1, "day": 5, "block_number": 9, "price_per_gram": 12},
        {"crop_id": 1, "grade": 1, "day": 5, "block_number": 8, "price_per_gram": 11},
        {"crop_id": 1, "grade": 1, "day": 3, "block_number": 2, "price_per_gram": 10},
        {"crop_id": 2, "grade": 1, "day": 5, "block_number": 7, "price_per_gram": 99},
    ]
    assert history_from(recent, [(1, 1)]) == {(1, 1): ((3, 10), (5, 12))}
    fc = {
        "available": True,
        "origin_price_per_gram": "1000",
        "points": [
            {"horizon": 1, "q50": "1010"},
            {"horizon": 2, "q50": "1050"},
            {"horizon": 4, "q50": "2000"},
        ],
    }
    assert forecast_change_bps(fc, 2) == 500
    assert forecast_change_bps({**fc, "available": False}, 2) is None
    assert forecast_change_bps(None, 2) is None


# ---------------------------------------------------------------------------- the fleet config


def test_the_dev_config_parses_and_every_bot_has_its_own_account() -> None:
    config = load_config(REPO_ROOT / "scenarios" / "bots" / "dev.yaml")
    accounts = [b.account for b in config.bots]
    assert len(set(accounts)) == len(accounts)
    assert {b.kind for b in config.bots} == {"market_maker", "trader", "consumer", "arbitrage"}
    assert all(20 <= b.account <= 29 for b in config.bots if b.kind != "market_maker")
    assert [b.name for b in only(config, ["mm"]).bots] == ["mm"]
    # capital_sim is also the capital limit of the strategy.
    by_name = {b.name: b for b in config.bots}
    assert make_strategy(by_name["fundamentalist"]).base.capital_wei == 10_000 * 10**18  # type: ignore[attr-defined]
    assert make_strategy(by_name["mm"]).params.capital_cap_wei == 100_000 * 10**18  # type: ignore[attr-defined]


def test_config_errors_are_caught_before_anything_runs(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="kind"):
        parse_config({"bots": [{"kind": "whale", "account": 20}]})
    with pytest.raises(ValueError, match="unique"):
        parse_config({"bots": [{"kind": "trader", "account": 20}, {"kind": "consumer", "account": 20}]})
    with pytest.raises(ValueError, match="unknown trader preset"):
        parse_config({"bots": [{"kind": "trader", "preset": "whale", "account": 20}]})
    with pytest.raises(ValueError, match="max_order_g"):
        parse_config({"bots": [{"kind": "trader", "account": 20, "limits": {"max_order_g": 1}}]})
    with pytest.raises(ValueError, match="unknown key"):
        parse_config({"bots": [{"kind": "trader", "account": 20, "budget": 1}]})
    with pytest.raises(ValueError, match="no bots"):
        parse_config({})
    with pytest.raises(ValueError, match="no such bot"):
        only(parse_config({"bots": [{"kind": "trader", "account": 20}]}), ["mm"])
    seeds = parse_config(
        {"seed": 3, "bots": [{"kind": "trader", "account": 20}, {"kind": "trader", "account": 21}]}
    )
    assert [b.seed for b in seeds.bots] == [3000, 3001]


# ---------------------------------------------------------------------------- following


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
    follow(fake, 0, on_round=reports.append, sleep=lambda _s: None, max_rounds=4)
    assert [r.day for r in reports] == [4, 5]


def test_a_wrong_chain_stops_follow() -> None:
    def run_once() -> RoundReport:
        raise BotError("bots only run on a local Anvil chain (31337)")

    with pytest.raises(BotError):
        follow(SimpleNamespace(run_once=run_once), 0, sleep=lambda _s: None, max_rounds=2)


def test_round_report_reads() -> None:
    r = RoundReport(
        bot="mm",
        day=7,
        lots=2,
        placed=3,
        cancelled=1,
        kept=2,
        position_g=5_000,
        budget_wei=10**22,
        commitment_wei=5 * 10**20,
    )
    assert str(r) == (
        "mm | day 7 | 2 lot(s) | placed 3 | cancelled 1 | kept 2 | position 5 kg"
        " | capital 500.00/10,000.00 SIM"
    )
    assert r.to_json()["budget_wei"] == str(10**22)
