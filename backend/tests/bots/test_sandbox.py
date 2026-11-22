"""The sandbox (M7.6.2): its exchange rules (the engine's and the API's), and whether the trader
bots trade realistically in it. Every behaviour is checked over several seeds; the numbers are in
docs/research/m7-6-2-trader-botlari.md."""

import math
import statistics
from pathlib import Path

import pytest
import yaml

from citrus.bots.common import BPS
from citrus.bots.fleet import BotSpec, make_strategy
from citrus.bots.sandbox import (
    KG,
    SIM,
    BotEntry,
    HalSpec,
    LotSpec,
    PricePath,
    Sandbox,
    SandboxConfig,
    parse_sandbox,
)
from citrus.bots.traders import make_trader
from citrus.config import REPO_ROOT
from citrus.exchange.order import BUY, PRICE_TICK, SELL

F = 25 * SIM // KG  # 25 SIM/kg
SANDBOX_YAML = REPO_ROOT / "scenarios" / "bots" / "sandbox.yaml"
SEEDS = range(8)


def tick(x: float) -> int:
    return int(x) // PRICE_TICK * PRICE_TICK


def bare(
    endowment: dict[str, int] | None = None, *, hal: bool = False, sim: dict[str, int] | None = None
) -> Sandbox:
    """An empty market with accounts but no bots: orders are placed by hand."""
    config = SandboxConfig(
        days=5,
        lots=(LotSpec(1, 1, 1, 0, 3, endowment or {"seller": 100 * KG}),),
        prices={(1, 1): PricePath(F)},
        hal={(1, 1): HalSpec(1_000 * KG, 4_000)} if hal else {},
        rounds_per_day=1,
    )
    sb = Sandbox(config, [], seed=0)
    for name, amount in (sim or {"buyer": 10_000 * SIM, "buyer2": 10_000 * SIM}).items():
        sb.fund(name, amount)
    return sb


# ---------------------------------------------------------------------------- the exchange rules


def test_price_time_priority_and_the_maker_s_price() -> None:
    sb = bare({"seller": 50 * KG, "seller2": 50 * KG})
    first = sb.place("seller", 1, SELL, tick(F), 5 * KG, 2, True)
    sb.place("seller2", 1, SELL, tick(F), 5 * KG, 2, True)
    cheaper = sb.place("seller2", 1, SELL, tick(F * 0.99), 5 * KG, 2, True)
    sb.place("buyer", 1, BUY, tick(F * 1.05), 8 * KG, 2, False)
    fills = [(sb.orders[f.maker].order_hash, f.amount, f.price) for f in sb.fills]
    assert fills == [(cheaper, 5 * KG, tick(F * 0.99)), (first, 3 * KG, tick(F))]  # price, then time
    assert sb.orders[first].remaining == 2 * KG


def test_post_only_that_would_cross_is_rejected_and_self_trade_cancels_the_taker() -> None:
    sb = bare({"seller": 50 * KG, "buyer": 10 * KG})
    sb.place("seller", 1, SELL, tick(F), 5 * KG, 2, True)
    assert sb.place("buyer", 1, BUY, tick(F), 1 * KG, 2, True) == "!post_only_would_cross"
    own = sb.place("buyer", 1, SELL, tick(F * 0.98), 2 * KG, 2, True)
    taker = sb.place("buyer", 1, BUY, tick(F * 1.1), 3 * KG, 2, False)
    assert sb.orders[taker].status == "cancelled" and sb.fills == []  # met its own sell first
    assert sb.orders[own].status == "open"


def test_order_intake_follows_the_api() -> None:
    sb = bare({"seller": 10 * KG}, sim={"buyer": 300 * SIM})
    assert sb.place("seller", 1, SELL, tick(F * 1.2), 6 * KG, 2, True).startswith("o")
    assert sb.place("seller", 1, SELL, tick(F * 1.2), 5 * KG, 2, True) == "!insufficient_lot_balance"
    # 11 kg at 25 + 1% fee = 277.75 SIM fits 300; one more kg (303 SIM in all) does not.
    assert sb.place("buyer", 1, BUY, tick(F), 11 * KG, 2, True).startswith("o")
    assert sb.place("buyer", 1, BUY, tick(F), 1 * KG, 2, True) == "!insufficient_sim"
    assert sb.place("buyer", 1, BUY, tick(F) + 1, 1 * KG, 2, True) == "!invalid_price_tick"
    assert sb.place("buyer", 1, BUY, tick(F), 999, 2, True) == "!order_too_small"


def test_settlement_charges_the_taker_and_conserves() -> None:
    sb = bare({"seller": 10 * KG})
    sb.place("seller", 1, SELL, tick(F), 4 * KG, 2, True)
    sb.place("buyer", 1, BUY, tick(F), 4 * KG, 2, False)
    seller_before, buyer_before = sb.accounts["seller"].sim, sb.accounts["buyer"].sim
    sb.run_round()  # settles after one round
    total = tick(F) * 4 * KG
    assert sb.accounts["buyer"].sim == buyer_before - total - total // 100
    assert sb.accounts["seller"].sim == seller_before + total
    assert sb.treasury == total // 100 and sb.accounts["buyer"].lots[1] == 4 * KG


def test_orders_expire_with_their_day_and_their_lot() -> None:
    sb = bare({"seller": 10 * KG})
    today = sb.place("seller", 1, SELL, tick(F), 1 * KG, 0, True)
    later = sb.place("seller", 1, SELL, tick(F * 1.1), 1 * KG, 9, True)
    sb.advance_day()
    assert sb.orders[today].status == "expired" and sb.orders[later].status == "open"
    for _ in range(3):
        sb.advance_day()
    assert sb.orders[later].status == "expired"  # the lot's last day (3) is over


def test_the_hal_pays_by_its_formula_and_refuses_over_its_quota() -> None:
    sb = bare({"seller": 1_500 * KG}, hal=True)
    assert sb.sell_to_hal("seller", 1, 100 * KG, 0) == "ok"
    assert sb.sell_to_hal("seller", 1, 901 * KG, 0) == "DailyLimitExceeded"
    assert sb.sell_to_hal("seller", 1, 10 * KG, F) == "PriceBelowMin"
    sb.check_conservation()
    assert sb.hal_burned == {1: 100 * KG}


# ---------------------------------------------------------------------------- realism


def induced_value_market(constrained: int, seed: int) -> float:
    """Gode & Sunder (1993): 8 buyers with values 0.85..1.13 F, 8 sellers with costs 0.83..1.11 F,
    one kilogram each; allocative efficiency = realised surplus / the most possible."""
    values = [8_500 + 400 * i for i in range(8)]
    costs = [8_300 + 400 * j for j in range(8)]
    limits = {
        "participation_bps": 3_000,
        "max_orders_per_day": 10_000,
        "max_notional_per_day_wei": 10**30,
        "max_order_g": KG,
        "max_position_lot_g": KG,
        "max_position_total_g": KG,
        "stop_buy_days": 0,
        "exit_days": 0,
    }
    noise = {"sigma_bps": 1_000, "k_max_bps": 0, "constrained": constrained}
    bots, endowment = [], {}
    for i, v in enumerate(values):
        t = make_trader(
            "trader",
            preset="noise",
            limits=limits,
            params={**noise, "max_buy_bps": v, "role": 1},
            seed=seed * 100 + i,
        )
        bots.append(BotEntry(f"b{i}", t, 1_000 * SIM))
    for j, c in enumerate(costs):
        t = make_trader(
            "trader",
            preset="noise",
            limits=limits,
            params={**noise, "min_sell_bps": c, "role": 2},
            seed=seed * 100 + 50 + j,
        )
        bots.append(BotEntry(f"s{j}", t, 0))
        endowment[f"s{j}"] = KG
    config = SandboxConfig(
        days=1, lots=(LotSpec(1, 1, 1, 0, 30, endowment),), prices={(1, 1): PricePath(F)}, rounds_per_day=400
    )
    result = Sandbox(config, bots, seed=seed).run()
    value = {f"b{i}": v for i, v in enumerate(values)}
    cost = {f"s{j}": c for j, c in enumerate(costs)}
    realised = sum(value[f.buyer] - cost[f.seller] for f in result.fills if f.status == "settled")
    best = sum(max(0, v - c) for v, c in zip(sorted(values, reverse=True), sorted(costs), strict=True))
    return realised / best


def test_budget_constraints_alone_make_the_market_efficient() -> None:
    zi_c = statistics.mean(induced_value_market(1, s) for s in range(10))
    zi_u = statistics.mean(induced_value_market(0, s) for s in range(10))
    assert zi_c >= 0.75, zi_c
    assert zi_u <= zi_c - 0.3, (zi_c, zi_u)


def test_arbitrage_clears_asks_under_the_hal() -> None:
    def run(with_arbitrageur: bool) -> tuple[str, int, int]:
        bots = [
            BotEntry("arb", make_trader("arbitrage", preset=None, limits={}, params={}, seed=1), 50_000 * SIM)
        ]
        config = SandboxConfig(
            days=1,
            lots=(LotSpec(1, 1, 1, 0, 60, {"careless": 200 * KG}),),
            prices={(1, 1): PricePath(F)},
            hal={(1, 1): HalSpec(1_000 * KG, 4_000)},
            rounds_per_day=12,
        )
        sb = Sandbox(config, bots if with_arbitrageur else [], seed=1)
        ask = sb.place("careless", 1, SELL, tick(F * 0.85), 60 * KG, 5, True)
        result = sb.run()
        return sb.orders[ask].status, result.hal_g, result.pnl.get("arb", 0)

    status, to_hal, pnl = run(True)
    assert (status, to_hal) == ("filled", 60 * KG) and pnl > 0
    assert run(False)[:2] == ("open", 0)


def consumer_volume(half_spread_bps: int, seed: int) -> int:
    mm = make_strategy(
        BotSpec(
            "mm",
            "market_maker",
            19,
            0,
            0,
            params={
                "half_spread_bps": half_spread_bps,
                "min_half_spread_bps": min(50, half_spread_bps),
                "inv_cap_lot_g": 10_000 * KG,
                "inv_cap_total_g": 10_000 * KG,
            },
        )
    )
    bots = [BotEntry("mm", mm, 10 * SIM)] + [
        BotEntry(
            f"c{i}",
            make_trader("consumer", preset=None, limits={}, params={"rest": 0}, seed=seed * 10 + i),
            50_000 * SIM,
            consumes=True,
        )
        for i in range(3)
    ]
    config = SandboxConfig(
        days=10, lots=(LotSpec(1, 1, 1, 0, 60, {"mm": 3_000 * KG}),), prices={(1, 1): PricePath(F)}
    )
    return Sandbox(config, bots, seed=seed).run().volume_g


def test_demand_slopes_down() -> None:
    volumes = [statistics.mean(consumer_volume(h, s) for s in range(5)) for h in (100, 500, 1_000, 1_400)]
    assert volumes == sorted(volumes, reverse=True) and volumes[0] > 3 * volumes[-1], volumes


def shocked_market(fundamentalists: int, seed: int) -> float:
    """The reference jumps 15% on day 3; the mean gap of the daily VWAP to it from then on."""
    limits = {"participation_bps": 3_000, "max_orders_per_day": 1_000, "max_notional_per_day_wei": 10**30}
    limits |= {"max_position_lot_g": 400 * KG, "max_position_total_g": 400 * KG}
    bots, endowment = [], {}
    for i in range(4):
        bots.append(
            BotEntry(
                f"n{i}",
                make_trader("trader", preset="noise", limits=limits, params={}, seed=seed * 100 + i),
                20_000 * SIM,
            )
        )
        endowment[f"n{i}"] = 100 * KG
    for i in range(fundamentalists):
        t = make_trader("trader", preset="fundamentalist", limits=limits, params={}, seed=seed * 100 + 20 + i)
        bots.append(BotEntry(f"f{i}", t, 20_000 * SIM))
        endowment[f"f{i}"] = 100 * KG
    config = SandboxConfig(
        days=12,
        lots=(LotSpec(1, 1, 1, 0, 60, endowment),),
        prices={(1, 1): PricePath(F, shock_day=3, shock_bps=1_500)},
        rounds_per_day=24,
    )
    sb = Sandbox(config, bots, seed=seed)
    result = sb.run()
    gaps = [abs(price / sb.ref(1, 1, day) - 1) for day, price in daily_vwap(result.fills).items() if day >= 3]
    return statistics.mean(gaps)


def daily_vwap(fills: list) -> dict[int, float]:  # type: ignore[type-arg]
    by_day: dict[int, list[tuple[int, int]]] = {}
    for f in fills:
        if f.status == "settled":
            by_day.setdefault(f.day, []).append((f.price, f.amount))
    return {d: sum(p * a for p, a in v) / sum(a for _, a in v) for d, v in sorted(by_day.items())}


def test_fundamentalists_pull_prices_to_the_reference() -> None:
    gaps = [statistics.mean(shocked_market(n, s) for s in SEEDS) for n in (0, 1, 3)]
    assert gaps[0] > gaps[1] > gaps[2], gaps
    assert gaps[2] < 0.05, gaps


def trending_market(chartists: int, seed: int) -> float:
    """The reference rises 1% a day; the slope of log daily VWAP (per day)."""
    limits = {"participation_bps": 3_000, "max_orders_per_day": 1_000, "max_notional_per_day_wei": 10**30}
    limits |= {"max_position_lot_g": 400 * KG, "max_position_total_g": 400 * KG}
    bots, endowment = [], {}
    for i in range(4):
        bots.append(
            BotEntry(
                f"n{i}",
                make_trader("trader", preset="noise", limits=limits, params={}, seed=seed * 100 + i),
                20_000 * SIM,
            )
        )
        endowment[f"n{i}"] = 100 * KG
    for i in range(chartists):
        t = make_trader("trader", preset="chartist", limits=limits, params={}, seed=seed * 100 + 40 + i)
        bots.append(BotEntry(f"c{i}", t, 20_000 * SIM))
        endowment[f"c{i}"] = 100 * KG
    series = tuple(tick(F * 1.01**d) for d in range(16))
    config = SandboxConfig(
        days=15,
        lots=(LotSpec(1, 1, 1, 0, 60, endowment),),
        prices={(1, 1): PricePath(F, kind="series", series=series)},
        rounds_per_day=24,
    )
    vwap = daily_vwap(Sandbox(config, bots, seed=seed).run().fills)
    xs = list(vwap)
    ys = [math.log(vwap[d]) for d in xs]
    mx, my = statistics.mean(xs), statistics.mean(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sum((x - mx) ** 2 for x in xs)


def test_chartists_carry_the_trend() -> None:
    noise_only = statistics.mean(trending_market(0, s) for s in SEEDS)
    with_chartists = statistics.mean(trending_market(1, s) for s in SEEDS)
    assert with_chartists > 0.01 and with_chartists > noise_only + 0.01, (noise_only, with_chartists)


def test_a_thin_market_with_every_bot_stays_sane() -> None:
    """The sandbox config (MM and every trader kind) for 60 days on several seeds: nothing is
    refused or busted, the books conserve SIM and produce every round (the sandbox checks), and
    every trade price lies between the Hal's lowest price and the highest willingness to pay."""
    raw = yaml.safe_load(SANDBOX_YAML.read_text(encoding="utf-8"))
    for seed in range(4):
        sb = parse_sandbox(raw, seed=seed, days=60)
        result = sb.run()
        assert result.settled > 50 and result.busted == 0 and result.rejections == []
        for f in result.fills:
            # A resting order may be from the day before (orders live a day), at that day's view.
            refs = [sb.ref(1, 1, d) for d in (max(0, f.day - 1), f.day)]
            assert min(refs) * (BPS - 4_000) // BPS <= f.price <= max(refs) * 11_500 // BPS + PRICE_TICK, f
        assert result.spoiled_g + result.consumed_g + result.hal_g > 0  # lots ended somewhere


def test_the_same_seed_gives_the_same_run() -> None:
    raw = yaml.safe_load(SANDBOX_YAML.read_text(encoding="utf-8"))
    a = parse_sandbox(raw, seed=5, days=20).run()
    b = parse_sandbox(raw, seed=5, days=20).run()
    c = parse_sandbox(raw, seed=6, days=20).run()
    assert a.log_hash == b.log_hash and a.summary() == b.summary()
    assert a.log_hash != c.log_hash


def test_the_sandbox_config_file_loads(tmp_path: Path) -> None:
    raw = yaml.safe_load(SANDBOX_YAML.read_text(encoding="utf-8"))
    sb = parse_sandbox(raw)
    assert {b.name for b in sb.bots} >= {"mm", "noise-1", "consumer-1", "arbitrage"}
    with pytest.raises(ValueError):
        parse_sandbox({**raw, "bots": [{"kind": "whale", "account": 1}]})
