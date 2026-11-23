"""The sandbox's tape and its operator queue (M7.6.3): the tape shows the book the sandbox really
had, settlement latency comes from the operator's capacity, and the measures move the way the
market does."""

import statistics

import yaml

from citrus.bots.fleet import BotSpec, make_strategy
from citrus.bots.sandbox import KG, SIM, BotEntry, LotSpec, PricePath, Sandbox, SandboxConfig, parse_sandbox
from citrus.bots.traders import make_trader
from citrus.config import REPO_ROOT
from citrus.exchange.metrics import quality
from citrus.exchange.metrics.tape import BookOrder
from citrus.exchange.order import BUY, PRICE_TICK, SELL

F = 25 * SIM // KG
SANDBOX_YAML = REPO_ROOT / "scenarios" / "bots" / "sandbox.yaml"


def tick(x: float) -> int:
    return int(x) // PRICE_TICK * PRICE_TICK


def test_the_tape_shows_the_book_the_sandbox_had() -> None:
    raw = yaml.safe_load(SANDBOX_YAML.read_text(encoding="utf-8"))
    sb = parse_sandbox(raw, seed=2, days=6)
    for _ in range(6):
        for _ in range(sb.config.rounds_per_day):
            sb.run_round()
            for lot_id in sb._snapped:  # pyright: ignore[reportPrivateUsage]
                last = [b for b in sb.tape.books if b.lot_id == lot_id][-1]
                for side, levels in ((BUY, last.bids), (SELL, last.asks)):
                    real = tuple(
                        BookOrder(sb.orders[h].price, sb.orders[h].remaining, sb.orders[h].trader)
                        for h in sb.books[lot_id][side]
                    )
                    assert levels == real
        sb.advance_day()
    tape = sb.tape_now()
    assert len(tape.trades) == len(sb.fills)
    assert [t.price for t in tape.trades] == [f.price for f in sb.fills]


def test_recording_does_not_change_the_run() -> None:
    raw = yaml.safe_load(SANDBOX_YAML.read_text(encoding="utf-8"))
    a = parse_sandbox(raw, seed=1, days=60).run()
    assert a.log_hash == "0xa85e749359b51053f24f07093ac33175b8cdd0b0a8cd4ab610b1cf95a10d2b8c"  # as in M7.6.2


def queued(batches: int | None, size: int) -> Sandbox:
    """Six crossing pairs in one round; the operator settles `batches` x `size` fills a round."""
    config = SandboxConfig(
        days=3,
        lots=(LotSpec(1, 1, 1, 0, 9, {"seller": 100 * KG}),),
        prices={(1, 1): PricePath(F)},
        rounds_per_day=10,
        settle_batches_per_round=batches,
        settle_batch_size=size,
    )
    sb = Sandbox(config, [], seed=0)
    sb.fund("buyer", 10_000 * SIM)
    for _ in range(6):
        sb.place("seller", 1, SELL, tick(F), KG, 1, True)
        sb.place("buyer", 1, BUY, tick(F), KG, 1, False)
    for _ in range(5):
        sb.run_round()
    return sb


def test_the_operator_queue_sets_the_latency() -> None:
    latency = quality(queued(1, 2).tape_now()).latency["match_to_settled"]
    # 2 fills settle a round: after 1, 1, 2, 2, 3, 3 rounds.
    assert (latency["p50"], latency["max"], latency["n"]) == (2, 3, 6)
    unlimited = quality(queued(None, 50).tape_now()).latency["match_to_settled"]
    assert (unlimited["p50"], unlimited["max"]) == (1, 1)
    assert queued(1, 2).max_queue == 6


def test_latency_grows_as_capacity_shrinks() -> None:
    raw = yaml.safe_load(SANDBOX_YAML.read_text(encoding="utf-8"))
    p95 = []
    for batches, size in ((None, 50), (1, 2), (1, 1)):
        market = {**raw["market"], "settle_batches_per_round": batches, "settle_batch_size": size}
        sb = parse_sandbox({**raw, "market": market}, seed=1, days=20)
        sb.run()
        p95.append(quality(sb.tape_now()).latency["match_to_settled"]["p95"])
    assert p95 == sorted(p95) and p95[0] == 1 and p95[-1] > p95[0], p95  # type: ignore[type-var]


def mm_market(half_spread_bps: int, seed: int) -> Sandbox:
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
    bots = [BotEntry("mm", mm, 100_000 * SIM)] + [
        BotEntry(
            f"c{i}",
            make_trader("consumer", preset=None, limits={}, params={"rest": 0}, seed=seed * 10 + i),
            50_000 * SIM,
            consumes=True,
        )
        for i in range(3)
    ]
    config = SandboxConfig(
        days=5, lots=(LotSpec(1, 1, 1, 0, 60, {"mm": 3_000 * KG}),), prices={(1, 1): PricePath(F)}
    )
    sb = Sandbox(config, bots, seed=seed)
    sb.run()
    return sb


def test_a_wider_market_maker_spread_is_measured_wider_and_costlier() -> None:
    spreads, costs, presence = [], [], []
    for h in (100, 400, 800):
        q = [quality(mm_market(h, s).tape_now(), participant="mm", max_spread_bps=1_000) for s in range(3)]
        spreads.append(statistics.mean(x.spread_bps["median"] for x in q))  # type: ignore[misc]
        costs.append(statistics.mean(x.cost_bps["50"]["round_trip"] for x in q))  # type: ignore[misc]
        presence.append(statistics.mean(x.participant_presence for x in q))  # type: ignore[misc]
    assert spreads == sorted(spreads) and spreads[-1] > 4 * spreads[0], spreads
    assert costs == sorted(costs), costs
    # Two-sided all along: it holds stock and bids; a 16% wide quote is not "competitive" at 10%.
    assert presence[0] > 0.95 and presence[-1] < 0.05, presence
