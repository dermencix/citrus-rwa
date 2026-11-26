"""The stress set (M7.6.4): scenario merging, strict mode, shocks and every scenario's checks."""

from pathlib import Path

import pytest

from citrus.bots.common import Actions, Decision, MarketView, Quote
from citrus.bots.limits import violations
from citrus.bots.sandbox import (
    KG,
    SIM,
    BotEntry,
    LotSpec,
    PricePath,
    Sandbox,
    SandboxConfig,
    SandboxError,
    expand_copies,
)
from citrus.bots.stress import load_scenario, merge, run_one, run_set, scenario_files
from citrus.bots.traders import make_trader
from citrus.exchange.order import PRICE_TICK, SELL

STRESS = Path(__file__).resolve().parents[3] / "scenarios" / "bots" / "stress"
REF = 25 * SIM // KG


def test_merge_drops_sets_and_adds_bots_and_replaces_market_keys() -> None:
    base = {
        "seed": 1,
        "description": "base",
        "windows": [{"name": "w", "from_day": 1, "days": 1}],
        "market": {"days": 60, "rounds_per_day": 12},
        "bots": [
            {"name": "mm", "kind": "market_maker", "capital_sim": 100, "params": {"a": 1, "b": 2}},
            {"name": "t", "kind": "trader"},
        ],
    }
    out = merge(
        base,
        {
            "market": {"days": 10},
            "bots_drop": ["t"],
            "bots_set": {"mm": {"capital_sim": 10, "params": {"b": 3}}},
            "bots_add": [{"name": "x", "kind": "trader"}],
        },
    )
    assert out["market"] == {"days": 10, "rounds_per_day": 12}
    assert [b["name"] for b in out["bots"]] == ["mm", "x"]
    assert out["bots"][0]["capital_sim"] == 10 and out["bots"][0]["params"] == {"a": 1, "b": 3}
    assert "windows" not in out and "description" not in out  # a scenario's own, not inherited
    assert base["bots"][0]["params"] == {"a": 1, "b": 2}  # the base is not changed
    with pytest.raises(ValueError, match="no bot named"):
        merge(base, {"bots_drop": ["nobody"]})
    with pytest.raises(ValueError, match="no bot named"):
        merge(base, {"bots_set": {"nobody": {}}})


def test_extends_resolves_relative_to_the_file(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text("seed: 3\nmarket: {days: 5}\nbots: [{name: m, kind: market_maker}]\n")
    (tmp_path / "b.yaml").write_text("extends: a.yaml\nmarket: {rounds_per_day: 2}\n")
    (tmp_path / "loop.yaml").write_text("extends: loop.yaml\n")
    assert load_scenario(tmp_path / "b.yaml") == {
        "seed": 3,
        "market": {"days": 5, "rounds_per_day": 2},
        "bots": [{"name": "m", "kind": "market_maker"}],
    }
    with pytest.raises(ValueError, match="extends itself"):
        load_scenario(tmp_path / "loop.yaml")


def test_copies_make_named_bots_with_their_own_accounts() -> None:
    out = expand_copies(
        [{"name": "n", "kind": "trader", "account": 30, "copies": 3}, {"name": "m", "account": 1}]
    )
    assert [(b["name"], b["account"]) for b in out] == [("n-1", 3001), ("n-2", 3002), ("n-3", 3003), ("m", 1)]
    assert all("copies" not in b for b in out)


def test_shocks_are_levels_not_cumulative() -> None:
    p = PricePath(REF, shocks=((5, -3_000), (8, 0), (10, 3_000)))
    assert [p.level_bps(d) for d in (0, 4, 5, 7, 8, 9, 10, 20)] == [0, 0, -3_000, -3_000, 0, 0, 3_000, 3_000]
    sb = Sandbox(SandboxConfig(days=12, lots=(), prices={(1, 1): p}), [], seed=0)
    assert (
        sb.ref(1, 1, day=4) == REF
        and sb.ref(1, 1, day=6) == REF * 7 // 10
        and sb.ref(1, 1, day=11) == REF * 13 // 10
    )
    # The old single shock still works.
    assert PricePath(REF, shock_day=3, shock_bps=500).level_bps(3) == 500


class _ShortSeller:
    """Offers twice what it holds."""

    def decide(self, market: MarketView, account: object) -> Decision:
        lot = market.lots[0]
        return Decision(
            Actions(place=(Quote(lot.lot_id, SELL, 0, 3000 * PRICE_TICK, 200 * KG, market.day + 1),))
        )


def test_strict_mode_stops_at_a_breach_the_exchange_would_only_refuse() -> None:
    config = SandboxConfig(
        days=2, lots=(LotSpec(1, 1, 1, 0, 30, {"s": 100 * KG}),), prices={(1, 1): PricePath(REF)}
    )
    lax = Sandbox(config, [BotEntry("s", _ShortSeller(), 0)], seed=0)
    lax.run()
    assert {r.code for r in lax.rejections} == {"insufficient_lot_balance"}
    from dataclasses import replace

    strict = Sandbox(replace(config, strict=True), [BotEntry("s", _ShortSeller(), 0)], seed=0)
    with pytest.raises(SandboxError, match="sells more than it holds"):
        strict.run()


def test_violations_name_each_broken_rule() -> None:
    from citrus.bots.common import AccountView, LotMarket
    from citrus.indexer.handlers.sim import UNLIMITED

    lot = LotMarket(1, 1, 1, 20, True, (), ())
    m = MarketView(10, 100, 10**6 * SIM, {}, (lot,), feed={(1, 1): REF})
    a = AccountView("me", 100 * SIM, UNLIMITED, {1: 10 * KG}, (), ())
    t = make_trader("trader", preset="noise", limits={"capital_wei": 50 * SIM}, params={}, seed=1)
    bad = Decision(
        Actions(
            cancel=("nope",),
            place=(
                Quote(1, 0, 0, 2500 * PRICE_TICK + 1, 10 * KG, 11),  # off the tick
                Quote(1, 0, 0, 2500 * PRICE_TICK, 1 * KG, 30),  # past the lot's last day
                Quote(1, 0, 0, 2500 * PRICE_TICK, 500, 11),  # under 1 kg
            ),
        )
    )
    wrong = violations(t, m, a, bad)
    assert any("not its own" in w for w in wrong)
    assert any("off the tick" in w for w in wrong)
    assert any("valid until day 30" in w for w in wrong)
    assert any("under the minimum" in w for w in wrong)
    assert any("exceed its capital" in w for w in wrong)  # 10 kg at 25 is 250 SIM > 50
    assert violations(t, m, a, Decision(Actions())) == []


def test_the_set_lists_the_baseline_first_and_every_scenario_extends_it() -> None:
    files = scenario_files(STRESS)
    names = [n for n, _ in files]
    assert names[0] == "baseline"
    assert set(names) >= {"no-mm", "low-liquidity", "heavy-flow", "price-shock", "outage"}
    for _, path in files:
        raw = load_scenario(path)
        assert raw["bots"] and raw["market"]["days"] == 60
    with pytest.raises(ValueError, match="no scenario named"):
        scenario_files(STRESS, ["nope"])


@pytest.mark.parametrize(
    "name", ["baseline", "no-mm", "low-liquidity", "heavy-flow", "price-shock", "outage"]
)
def test_every_scenario_passes_its_checks_on_a_short_run(name: str) -> None:
    report = run_set(scenario_files(STRESS, [name]), [1], days=6)
    assert not report.errors, report.errors
    (r,) = report.runs
    assert r.ok, r.checks
    assert r.checks["deterministic"]
    assert r.summary["trades"] > 0


def test_an_outage_lengthens_settlement_and_the_queue_clears() -> None:
    outage = run_one("outage", load_scenario(STRESS / "outage.yaml"), 1, days=24)
    assert outage.ok, outage.checks
    rounds_a_day = 13  # 12 rounds and the settlement delay
    assert outage.market["latency_max"] is not None and outage.market["latency_max"] > rounds_a_day
    during = outage.windows["kesinti (20-21)"]
    assert during["unsettled"] == 0  # all settled once the operator was back
    assert outage.max_queue > 4


def test_a_shock_moves_the_market_after_it() -> None:
    r = run_one("price-shock", load_scenario(STRESS / "price-shock.yaml"), 1, days=26)
    assert r.ok, r.checks
    assert set(r.windows) >= {"önce (15-19)", "düşüş (20-24)"}
    before, after = r.windows["önce (15-19)"], r.windows["düşüş (20-24)"]
    assert before["trades"] and after["trades"]
    assert "day 20" in r.catch_up


def test_a_taking_sell_must_beat_the_hal_after_the_taker_fee() -> None:
    """M7 review P3: a sell that may take pays the fee out of its proceeds, so the shared rule
    compares it with the Hal after the fee; a resting (postOnly) sell pays none."""
    from citrus.bots.common import AccountView, HalProduct, LotMarket, hal_floor
    from citrus.indexer.handlers.sim import UNLIMITED

    lot = LotMarket(1, 1, 1, 20, True, (), ())
    product = HalProduct(REF, 1_000 * KG, 4_000, 0)
    m = MarketView(10, 100, 10**6 * SIM, {(1, 1): product}, (lot,), feed={(1, 1): REF})
    a = AccountView("me", 0, UNLIMITED, {1: 10 * KG}, (), ())
    t = make_trader("trader", preset="noise", limits={}, params={}, seed=1)
    gross = hal_floor(product, 10 * KG, m.hal_budget)
    net = hal_floor(product, 10 * KG, m.hal_budget, m.fee_bps)

    def sell(price: int, *, post_only: bool) -> list[str]:
        q = Quote(1, SELL, 0, price, 10 * KG, 10, post_only=post_only)
        return violations(t, m, a, Decision(Actions(place=(q,))))

    assert sell(gross, post_only=True) == []
    assert any("under what the Hal pays" in w for w in sell(gross, post_only=False))
    assert sell(net, post_only=False) == []


def test_the_holders_table_shows_the_starting_stock_and_what_is_left() -> None:
    """M7 review: the stock column was the starting stock under the name "in hand". The holders'
    starting stock is what they sold on the exchange, sold to the Hal and still hold at the end."""
    from citrus.bots.stress import markdown

    report = run_set(scenario_files(STRESS, ["baseline"]), [1], days=6)
    (r,) = report.runs
    h = r.holders
    assert h["endowed_kg"] > 0
    assert h["endowed_kg"] == pytest.approx(h["exchange_kg"] + h["hal_kg"] + h["left_kg"])
    assert h["left_kg"] < h["endowed_kg"]  # they sold some in six days
    out = markdown(report)
    assert "| Başlangıç stoku (kg) | Borsada satılan (kg) | Hal'e (kg) | Elde kalan (kg) |" in out
    assert "| Elde (kg) |" not in out
