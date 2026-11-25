"""M7.6.2 end to end: the fleet (the market maker and one bot of every trader kind) on a real chain,
engine, API and operator. The API refuses none of their orders, fills settle, the arbitrageur clears
an ask under the Hal's price and sells to the Hal, the consumer keeps what it buys, and `verify`
and the supply and stock reports stay clean. Skipped without Foundry or cargo."""

import itertools
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine
from web3 import Web3

from citrus.bots.client import ApiClient, BotAccount
from citrus.bots.common import Quote
from citrus.bots.fleet import Fleet, parse_config
from citrus.bots.sandbox import KG, SIM
from citrus.config import Settings
from citrus.db.session import session_scope
from citrus.domain.reports import money_supply, stock
from citrus.exchange.order import PRICE_TICK, SELL
from citrus.indexer.verify import verify
from tests.integration.bot_stack import ApiOverTestClient, exchange_stack, sync
from tests.integration.test_exchange import AYSE, Stack, client_for, send

pytestmark = pytest.mark.integration

PORT = 8570
REF = 25 * SIM // KG

CONFIG = {
    "seed": 4,
    "bots": [
        {"name": "mm", "kind": "market_maker", "account": 19, "capital_sim": 20_000},
        {
            "name": "noise",
            "kind": "trader",
            "preset": "noise",
            "account": 20,
            "capital_sim": 3_000,
            "limits": {"participation_bps": 8_000},
        },
        {
            "name": "fundamentalist",
            "kind": "trader",
            "preset": "fundamentalist",
            "account": 22,
            "capital_sim": 3_000,
            "limits": {"participation_bps": 10_000},
        },
        {"name": "chartist", "kind": "trader", "preset": "chartist", "account": 23, "capital_sim": 3_000},
        {
            "name": "consumer",
            "kind": "consumer",
            "account": 25,
            "capital_sim": 5_000,
            "limits": {"participation_bps": 10_000},
            "params": {"daily_demand_g": 5_000, "demand_var_bps": 0, "wtp_min_bps": 10_500},
        },
        {"name": "arbitrage", "kind": "arbitrage", "account": 27, "capital_sim": 5_000},
    ],
}


@pytest.fixture(scope="module")
def stack(engine: Engine, settings: Settings) -> Iterator[Stack]:
    with exchange_stack(engine, settings, PORT) as s:
        yield s


def test_the_fleet_trades_on_the_real_exchange(stack: Stack, engine: Engine) -> None:
    registry, w3 = stack.lc.registry, stack.lc.registry.w3
    admin = next(iter(w3.eth.accounts))
    sync(stack, engine)
    api = client_for(stack, engine)
    lot = api.get("/lots/1").json()
    crop, grade = lot["crop_id"], lot["grade"]
    hal, sim, clock = (
        registry.contract("HalBuyer"),
        registry.contract("MockSIM"),
        registry.contract("SimClock"),
    )
    # The Hal buys this product (its quota already 60% used by holders outside the exchange is not
    # modelled on chain; a small quota keeps its price near the reference).
    send(registry, hal.functions.configureProduct(crop, grade, REF, 500 * KG, 4_000), admin)
    send(registry, sim.functions.mint(hal.address, 50_000 * SIM, "hal budget"), admin)

    fleet = Fleet(
        registry,
        parse_config(CONFIG),
        api_url="",
        fee_bps=stack.lc.settings.exchange_fee_bps,
        http=lambda: ApiOverTestClient(client_for(stack, engine)),
    )
    fleet.check()
    setup = fleet.setup(admin)
    assert all(lines for lines in setup.values())
    assert fleet.setup(admin) == {name: [] for name in setup}
    sync(stack, engine)

    # Ayşe sells all she holds of the lot at 20 SIM/kg: far under what the Hal pays. The consumer
    # takes its need (5 kg), the arbitrageur the rest.
    ayse_api = ApiClient("", http=ApiOverTestClient(client_for(stack, engine)))
    ayse = BotAccount(registry, ayse_api, Web3.to_checksum_address(AYSE), salt=itertools.count(1).__next__)
    ayse.setup(0, admin, "unused", hal=False)
    sync(stack, engine)
    day = api.get("/clock").json()["day"]
    held = next(
        h["balance"] for h in api.get(f"/accounts/{AYSE}/portfolio").json()["lots"] if h["lot_id"] == 1
    )
    assert held >= 8 * KG
    ayse.place(Quote(1, SELL, 0, 2_000 * PRICE_TICK, held, day, True), 0)

    reports = []
    for d in range(3):
        for _ in range(6):
            reports += fleet.run_once()
            sync(stack, engine)
        send(registry, clock.functions.advanceTo(day + d + 1), admin)
        sync(stack, engine)

    refused = [(r.bot, code) for r in reports for code in r.rejected if not code.startswith("cancel:")]
    assert refused == [], refused
    fills = api.get("/exchange/fills?lot=1&limit=1000").json()
    names = {
        Web3.to_checksum_address(list(w3.eth.accounts)[b["account"]]).lower(): b["name"]
        for b in CONFIG["bots"]
    }
    names[AYSE] = "ayse"
    trades = [(names.get(f["buyer"], "?"), names.get(f["seller"], "?"), f["status"]) for f in fills]
    assert all(status in ("settled", "busted") for *_, status in trades)
    assert sum(1 for *_, s in trades if s == "busted") == 0
    assert ("arbitrage", "ayse", "settled") in trades
    assert any(buyer == "consumer" for buyer, _, s in trades if s == "settled")
    assert sum(r.hal_sold_g for r in reports if r.bot == "arbitrage") >= held - 5 * KG
    consumer = next(a for a, n in names.items() if n == "consumer")
    held = api.get(f"/accounts/{consumer}/portfolio").json()["lots"]
    assert held and held[0]["balance"] > 0  # consumed: kept, never sold

    with session_scope(engine) as s:
        assert verify(s, registry) == []
        assert all(c.ok for c in money_supply(s, hal.address.lower()).checks)
        assert all(c.ok for c in stock(s).checks)

    # M8.6: the terminal's view of the lot (indexed state + the engine's book) is what the bots read.
    from citrus.api.market_view import lot_view
    from citrus.db.models import Lot
    from citrus.exchange.engine_client import EngineClient

    sync(stack, engine)
    seen = fleet.market.read()
    with session_scope(engine) as s:
        lot_row = s.get(Lot, 1)
        assert lot_row is not None
        view = lot_view(s, EngineClient(stack.engine_url), lot_row, seen.day)
    product = (crop, grade)
    assert view.lot == seen.lot(1)
    assert view.market.anchor(crop, grade) == seen.anchor(crop, grade) > 0
    assert view.market.hal[product] == seen.hal[product]
    assert view.market.feed.get(product) == seen.feed.get(product)
    assert view.market.history.get(product) == seen.history.get(product)
    assert view.market.forecast_bps.get(product) == seen.forecast_bps.get(product)
