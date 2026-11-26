"""The sandbox stress set (M7.6.4): `citrus bots stress`.

Each scenario is a sandbox config (`scenarios/bots/stress/*.yaml`). One may extend another:

    extends: baseline.yaml   # relative to this file
    market: {...}            # keys replace the base's (products and lots as a whole)
    bots_drop: [mm]          # by name
    bots_set: {mm: {capital_sim: 10000}}   # keys replace (params and limits are merged)
    bots_add: [...]          # appended; `copies: N` makes N bots
    windows: [{name: crash, from_day: 20, days: 5}]   # measured apart
    allow_busts: false

A run is strict (every decision checked against `limits.violations`), conservation is checked every
round, and the checks below must hold. Everything is seeded: the same scenario and seed give the
same `log_hash`; the first seed runs twice to show it.
"""

import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from citrus.bots.sandbox import KG, SIM, Sandbox, SandboxError, parse_sandbox
from citrus.exchange.metrics.measures import quality
from citrus.exchange.metrics.tape import Tape

BASELINE = "baseline"
MERGED_BOT_KEYS = ("params", "limits")


# ---------------------------------------------------------------------------- scenarios


def load_scenario(path: Path, _seen: tuple[Path, ...] = ()) -> dict[str, Any]:
    """A scenario with its `extends` chain resolved."""
    path = path.resolve()
    if path in _seen:
        raise ValueError(f"{path.name}: extends itself")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    parent = raw.pop("extends", None)
    if parent is None:
        return raw
    return merge(load_scenario(path.parent / parent, (*_seen, path)), raw)


def merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in base.items() if k not in ("description", "windows")}
    for key, value in over.items():
        if key == "market":
            out["market"] = {**(base.get("market") or {}), **(value or {})}
        elif key not in ("bots_drop", "bots_set", "bots_add"):
            out[key] = value
    bots = [dict(b) for b in out.get("bots") or []]
    drop = set(over.get("bots_drop") or [])
    unknown = drop - {b["name"] for b in bots}
    if unknown:
        raise ValueError(f"bots_drop: no bot named {', '.join(sorted(unknown))}")
    bots = [b for b in bots if b["name"] not in drop]
    for name, changes in (over.get("bots_set") or {}).items():
        target = next((b for b in bots if b["name"] == name), None)
        if target is None:
            raise ValueError(f"bots_set: no bot named {name}")
        for k, v in changes.items():
            target[k] = {**(target.get(k) or {}), **v} if k in MERGED_BOT_KEYS else v
    out["bots"] = bots + [dict(b) for b in over.get("bots_add") or []]
    return out


def scenario_files(directory: Path, only: list[str] | None = None) -> list[tuple[str, Path]]:
    """The scenarios of a directory, the baseline first."""
    files = sorted(directory.glob("*.yaml"), key=lambda p: (p.stem != BASELINE, p.stem))
    if only:
        missing = set(only) - {p.stem for p in files}
        if missing:
            raise ValueError(f"no scenario named {', '.join(sorted(missing))}")
        files = [p for p in files if p.stem in only]
    return [(p.stem, p) for p in files]


# ---------------------------------------------------------------------------- one run


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def headline(tape: Tape, sb: Sandbox) -> dict[str, float | None]:
    """The few numbers a stress table compares (the first product; the set has one)."""
    rpd = sb.config.rounds_per_day
    participant = "mm" if any(b.name == "mm" for b in sb.bots) else None
    q = quality(tape, horizons=(rpd,), participant=participant)
    lat = q.latency.get("match_to_settled", {})
    depth = q.depth_band_kg.get("200", {})
    cost = q.cost_bps.get("50", {})
    return {
        "trades": q.trades,
        "volume_kg": q.volume_kg,
        "two_sided": q.two_sided_share,
        "empty": q.empty_share,
        "spread_median_bps": q.spread_bps.get("median"),
        "spread_p90_bps": q.spread_bps.get("p90"),
        "depth_bid_kg": depth.get("bid"),
        "depth_ask_kg": depth.get("ask"),
        "cost_50kg_bps": cost.get("round_trip"),
        "fillable_50kg": cost.get("fillable_share"),
        "mm_presence": q.participant_presence,
        "mm_obligation": q.participant_obligation,
        "price_vs_ref_bps": q.price_vs_ref_bps,
        "latency_p50": lat.get("p50"),
        "latency_p95": lat.get("p95"),
        "latency_max": lat.get("max"),
        "unsettled": q.unsettled,
    }


def catch_up_days(sb: Sandbox, tape: Tape, shock_day: int, before_day: int) -> float | None:
    """Days from a shock until the book's mid first comes within half the shock's move of the new
    reference (None: it never did, or there was no move)."""
    product = next(iter(sb.paths))
    old, new = sb.ref(*product, day=before_day), sb.ref(*product, day=shock_day)
    move = abs(new - old)
    start = sb.day_rounds.get(shock_day)
    if move == 0 or start is None:
        return None
    for b in sorted(tape.books, key=lambda s: (s.t, s.seq)):
        if b.t >= start and b.mid is not None and abs(b.mid - new) <= move / 2:
            return (b.t - start) / (sb.config.rounds_per_day + sb.config.settle_delay_rounds)
    return None


@dataclass
class RunResult:
    scenario: str
    seed: int
    days: int
    log_hash: str
    summary: dict[str, Any]
    market: dict[str, float | None]
    windows: dict[str, dict[str, float | None]]
    catch_up: dict[str, float | None]
    pnl_by_day: dict[str, list[float]]  # mm and every kind's total, SIM, day by day
    holders: dict[str, float]
    max_queue: int
    checks: dict[str, bool] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return all(self.checks.values())

    def to_json(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "seed": self.seed,
            "days": self.days,
            "log_hash": self.log_hash,
            "ok": self.ok,
            "checks": self.checks,
            "summary": self.summary,
            "market": self.market,
            "windows": self.windows,
            "catch_up_days": self.catch_up,
            "holders": self.holders,
            "max_queue": self.max_queue,
            "pnl_by_day_sim": self.pnl_by_day,
        }


def run_one(name: str, raw: dict[str, Any], seed: int, days: int | None = None) -> RunResult:
    raw = {**raw, "market": {**(raw.get("market") or {}), "strict": True}}
    sb = parse_sandbox(raw, seed=seed, days=days)
    rpd = sb.config.rounds_per_day
    tracked = ["mm"] if any(b.name == "mm" for b in sb.bots) else []
    pnl_by_day: dict[str, list[float]] = {n: [] for n in tracked}
    for _ in range(sb.config.days):
        for _ in range(rpd):
            sb.run_round()
        sb.advance_day()
        for n in tracked:
            pnl_by_day[n].append((sb.value_of(n) - sb.start_value[n]) / SIM)
    result = sb.result()
    tape = sb.tape_now()
    windows: dict[str, dict[str, float | None]] = {}
    for w in raw.get("windows") or []:
        start = sb.day_rounds.get(int(w["from_day"]))
        end = sb.day_rounds.get(int(w["from_day"]) + int(w["days"]))
        if start is None:
            continue
        windows[str(w["name"])] = headline(tape.window(start, end if end is not None else tape.end_t), sb)
    catch: dict[str, float | None] = {}
    product = next(iter(sb.config.prices.values()), None)
    if product is not None:
        for day, _ in sorted(product.shocks):
            catch[f"day {day}"] = catch_up_days(sb, tape, day, day - 1)
    holder_names = {b.name for b in sb.bots if type(b.strategy).__name__ == "HolderSeller"}
    settled = [f for f in result.fills if f.status == "settled"]
    holders = {
        "exchange_kg": sum(f.amount for f in settled if f.seller in holder_names) / KG,
        "hal_kg": sum(
            e.detail["grams"]
            for e in sb.events
            if e.kind == "hal" and e.outcome == "ok" and e.trader in holder_names
        )
        / KG,
        "endowed_kg": sum(g for lot in sb.config.lots for n, g in lot.endowment.items() if n in holder_names)
        / KG,
        # What the holders still hold at the end of the run (M7 review: not the starting stock).
        "left_kg": sum(sum(sb.accounts[n].lots.values()) for n in sorted(holder_names)) / KG,
    }
    checks = {
        "strict": True,  # a breach raises
        "conserved": True,  # checked every round; a breach raises
        "no_rejections": not result.rejections,
        "no_busts": result.busted == 0 or bool(raw.get("allow_busts")),
        "queue_drained": all(f.status != "matched" for f in result.fills),
    }
    return RunResult(
        name,
        seed,
        result.days,
        result.log_hash,
        result.summary(),
        headline(tape, sb),
        windows,
        catch,
        pnl_by_day,
        holders,
        sb.max_queue,
        checks,
    )


@dataclass
class StressReport:
    seeds: list[int]
    runs: list[RunResult]
    errors: dict[str, str]  # scenario -> what stopped it (a strict breach, conservation)

    @property
    def ok(self) -> bool:
        return not self.errors and all(r.ok for r in self.runs)

    def scenarios(self) -> list[str]:
        out: list[str] = []
        for r in self.runs:
            if r.scenario not in out:
                out.append(r.scenario)
        return out

    def of(self, scenario: str) -> list[RunResult]:
        return [r for r in self.runs if r.scenario == scenario]

    def averaged(
        self, scenario: str, part: str = "market", window: str | None = None
    ) -> dict[str, float | None]:
        runs = self.of(scenario)
        rows = [r.windows.get(window, {}) for r in runs] if window else [getattr(r, part) for r in runs]
        keys = list(rows[0]) if rows else []
        return {k: _mean([float(v) for row in rows if (v := row.get(k)) is not None]) for k in keys}

    def to_json(self) -> dict[str, Any]:
        return {
            "seeds": self.seeds,
            "ok": self.ok,
            "errors": self.errors,
            "scenarios": {
                s: {
                    "market": self.averaged(s),
                    "windows": {
                        w: self.averaged(s, window=w) for w in (self.of(s)[0].windows if self.of(s) else {})
                    },
                }
                for s in self.scenarios()
            },
            "runs": [r.to_json() for r in self.runs],
        }


def run_set(
    files: list[tuple[str, Path]], seeds: list[int], days: int | None = None, *, determinism: bool = True
) -> StressReport:
    runs: list[RunResult] = []
    errors: dict[str, str] = {}
    for name, path in files:
        raw = load_scenario(path)
        try:
            for i, seed in enumerate(seeds):
                r = run_one(name, raw, seed, days)
                if determinism and i == 0:
                    r.checks["deterministic"] = run_one(name, raw, seed, days).log_hash == r.log_hash
                runs.append(r)
        except SandboxError as exc:
            errors[name] = str(exc)
    return StressReport(seeds, runs, errors)


# ---------------------------------------------------------------------------- the report (Turkish)


def _f(v: float | None, fmt: str = ".1f") -> str:
    return "—" if v is None else f"{v:{fmt}}"


def _p(v: float | None) -> str:
    return "—" if v is None else f"%{v * 100:.0f}"


def _delta(v: float | None, base: float | None, fmt: str = "+.1f", pct: bool = False) -> str:
    if v is None or base is None:
        return "—"
    d = v - base
    return f"{d * 100:+.0f} puan" if pct else f"{d:{fmt}}"


def _row(name: str, m: dict[str, float | None], extra: list[str]) -> str:
    cells = [
        name,
        f"{_f(m.get('trades'), '.0f')} · {_f(m.get('volume_kg'), '.0f')}",
        _p(m.get("two_sided")),
        f"{_f(m.get('spread_median_bps'), '.0f')} / {_f(m.get('spread_p90_bps'), '.0f')}",
        f"{_f(m.get('depth_bid_kg'), '.0f')} / {_f(m.get('depth_ask_kg'), '.0f')}",
        f"{_f(m.get('cost_50kg_bps'), '.0f')} · {_p(m.get('fillable_50kg'))}",
        _p(m.get("mm_presence")),
        _p(m.get("mm_obligation")),
        f"{_f(m.get('latency_p95'))} / {_f(m.get('latency_max'))}",
        *extra,
    ]
    return "| " + " | ".join(cells) + " |"


MARKET_HEADER = [
    "Senaryo",
    "İşlem · kg",
    "İki taraflı",
    "Spread medyan / p90 (bps)",
    "±%2 derinlik alış / satış (kg)",
    "50 kg gidiş-dönüş (bps) · doldurulabilir",
    "MM varlığı",
    "MM uyumu (≥ 10 kg)",
    "Uzlaşma p95 / en çok (tur)",
]


def markdown(report: StressReport) -> str:
    lines = [f"# Stres seti (kum havuzu) — seed'ler {', '.join(map(str, report.seeds))}", ""]
    lines.append("Değerler seed ortalamasıdır. Zaman birimi tur; bir gün = turlar + uzlaşma gecikmesi.")
    lines.append("")
    header = [*MARKET_HEADER, "En uzun kuyruk", "Tüketici alımı (kg)", "Hal'e (kg)", "Kontroller"]
    lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for s in report.scenarios():
        runs = report.of(s)
        consumers = _mean([sum(c["bought_kg"] for c in r.summary["consumers"].values()) for r in runs])
        failed = sorted({k for r in runs for k, v in r.checks.items() if not v})
        lines.append(
            _row(
                s,
                report.averaged(s),
                [
                    _f(_mean([float(r.max_queue) for r in runs]), ".0f"),
                    _f(consumers, ".0f"),
                    _f(_mean([float(r.summary["to_hal_kg"]) for r in runs]), ".0f"),
                    "temiz" if not failed else "HATA: " + ", ".join(failed),
                ],
            )
        )
    for s, err in sorted(report.errors.items()):
        lines.append(f"| {s} | durdu: {err} |" + " |" * (len(header) - 2))
    if BASELINE in report.scenarios():
        base = report.averaged(BASELINE)
        lines += ["", "## Temele göre fark", ""]
        dh = [
            "Senaryo",
            "İki taraflı",
            "Spread medyan (bps)",
            "50 kg gidiş-dönüş (bps)",
            "MM varlığı",
            "MM uyumu",
            "Uzlaşma p95 (tur)",
        ]
        lines += ["| " + " | ".join(dh) + " |", "|" + "---|" * len(dh)]
        for s in report.scenarios():
            if s == BASELINE:
                continue
            m = report.averaged(s)
            lines.append(
                "| "
                + " | ".join(
                    [
                        s,
                        _delta(m["two_sided"], base["two_sided"], pct=True),
                        _delta(m["spread_median_bps"], base["spread_median_bps"], "+.0f"),
                        _delta(m["cost_50kg_bps"], base["cost_50kg_bps"], "+.0f"),
                        _delta(m["mm_presence"], base["mm_presence"], pct=True),
                        _delta(m.get("mm_obligation"), base.get("mm_obligation"), pct=True),
                        _delta(m["latency_p95"], base["latency_p95"]),
                    ]
                )
                + " |"
            )
    for s in report.scenarios():
        runs = report.of(s)
        if not runs[0].windows:
            continue
        lines += ["", f"## {s}: pencereler", ""]
        lines += [
            "| " + " | ".join(["Pencere", *MARKET_HEADER[1:]]) + " |",
            "|" + "---|" * len(MARKET_HEADER),
        ]
        for w in runs[0].windows:
            lines.append(_row(w, report.averaged(s, window=w), []))
        catch = {
            k: _mean([v for r in runs if (v := r.catch_up.get(k)) is not None]) for k in runs[0].catch_up
        }
        if catch:
            lines.append("")
            lines.append(
                "Yakalama (mid'in yeni referansa şokun yarısı kadar yaklaşması, gün): "
                + ", ".join(f"{k.replace('day', 'gün')}: {_f(v, '.2f')}" for k, v in catch.items())
            )
    holder_rows = [(s, report.of(s)) for s in report.scenarios() if report.of(s)[0].holders["endowed_kg"]]
    if holder_rows:
        lines += ["", "## Hak sahibi satıcıları", ""]
        lines += [
            "| Senaryo | Başlangıç stoku (kg) | Borsada satılan (kg) | Hal'e (kg) | Elde kalan (kg) |",
            "|---|---|---|---|---|",
        ]
        for s, runs in holder_rows:
            h = {k: _mean([r.holders[k] for r in runs]) for k in runs[0].holders}
            cells = [_f(h[k], ".0f") for k in ("endowed_kg", "exchange_kg", "hal_kg", "left_kg")]
            lines.append(f"| {s} | {' | '.join(cells)} |")
    mm_rows = [(s, report.of(s)) for s in report.scenarios() if report.of(s)[0].pnl_by_day.get("mm")]
    if mm_rows:
        lines += ["", "## Piyasa yapıcının kâr/zararı (SIM, referansla değerlenmiş, gün sonu)", ""]
        lines += ["| Senaryo | Son gün | En düşük | En düşük gün |", "|---|---|---|---|"]
        for s, runs in mm_rows:
            days = len(runs[0].pnl_by_day["mm"])
            avg = [statistics.fmean(r.pnl_by_day["mm"][d] for r in runs) for d in range(days)]
            low = min(range(days), key=lambda d: avg[d])
            lines.append(f"| {s} | {avg[-1]:,.0f} | {avg[low]:,.0f} | {low + 1} |")
    lines += ["", f"Sonuç: {'bütün kontroller temiz' if report.ok else 'KONTROL HATASI'}.", ""]
    return "\n".join(lines)
