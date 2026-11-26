"""Tree valuation (design doc §11.3, ADR-0008): discounted expected cash flows of a tree NFT.

    V = sum_s E[N_s] / (1 + r)^t_s

`N_s` is the beneficiary's share of season s's harvest, valued at what one expected kg brings in
the M6.3 scenarios (weather year x price year, as of the valuation date) under the risk-neutral
(lambda = 0) split. Future seasons keep that real value per kg (1 SIM = 1 real TL, so `r` is a
real rate); their expected kg follow the simulation's yield model (age, alternate bearing, weather
1). `t_s` is the time in years from the valuation day to the middle of season s's harvest window.
A harvest share leaves no costs to the beneficiary. Fixed-fee and hybrid agreements (M11, ADR-0013)
charge a service fee per tree on the season's plan deadline, discounted from that day: the net flow
is the share's value minus the fee, and a tree's value can be negative.

Pure: the scenario set comes from `citrus.plan.scenarios`; nothing here reads the database.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from citrus.plan import cvar
from citrus.plan.scenarios import ScenarioSet
from citrus.simulation import model
from citrus.simulation.scenario import BPS, TreeSpec

MODEL_VERSION = "value-v1"
RATES: tuple[float, ...] = (0.04, 0.08, 0.12)  # sensitivity shown next to the scenario's own rate
DAYS_PER_YEAR = 365.25
WEI_PER_SIM_PER_KG = 10**15  # 1 SIM/kg = 10^18 wei / 1000 g


@dataclass(frozen=True)
class Basis:
    """What one expected kg of a season brings, from one scenario set."""

    value_per_kg: float  # E[R] of the lambda = 0 split, SIM per expected kg
    tail_per_kg: float  # mean of its worst (1 - alpha) scenarios
    scenarios: int


def basis(sset: ScenarioSet, alpha: float = 0.9) -> Basis:
    split = cvar.solve(sset.r, sset.w, alpha=alpha, lam=0.0)
    return Basis(value_per_kg=split.mean, tail_per_kg=split.tail, scenarios=int(sset.r.shape[0]))


@dataclass(frozen=True)
class Flow:
    marketing_year: int
    day: int  # SimClock day the cash is expected: the middle of the season's harvest window
    grams: int  # the tree's expected harvest (weather 1)
    net_wei: int  # the beneficiary's expected share of it, SIM-wei
    fee_wei: int = 0  # the season's service fee for the tree (M11), paid on `fee_day`
    fee_day: int | None = None  # the season's plan deadline; None when there is no fee

    def present(self, today: int, rate: float) -> float:
        """The share discounted from its cash day, minus the fee discounted from its own day."""
        value = self.net_wei * discount(self.day, today, rate)
        if self.fee_wei:
            value -= self.fee_wei * discount(
                self.fee_day if self.fee_day is not None else self.day, today, rate
            )
        return value

    def row(self) -> list[object]:
        """Stored JSON row: 4 items as before M11, 6 when the season charges a fee."""
        base: list[object] = [self.marketing_year, self.day, self.grams, str(self.net_wei)]
        return [*base, str(self.fee_wei), self.fee_day] if self.fee_wei else base


Season = tuple[int, int, int] | tuple[int, int, int, int, int]


def flows(
    tree: TreeSpec,
    seasons: Iterable[Season],
    *,
    value_per_kg: float,
    max_age: int,
) -> list[Flow]:
    """One flow per (marketing year, cash day, beneficiary share bps[, fee wei, fee day]) in `seasons`
    while the tree is at most `max_age` years old.

    Rounding: the beneficiary's grams round down as in the contract (`floor(g * bps / 10000)`), the
    value per gram rounds to whole wei, and their product is exact. The fee is exact wei.
    """
    if value_per_kg < 0:
        raise ValueError("value per kg must be >= 0")
    wei_per_gram = round(value_per_kg * WEI_PER_SIM_PER_KG)
    out = []
    for season in seasons:
        year, day, share_bps = season[:3]
        fee_wei, fee_day = (season[3], season[4]) if len(season) == 5 else (0, None)
        age = year - tree.planting_year
        if age > max_age:
            break
        grams = model.expected_tree_grams(tree, year)
        net = grams * share_bps // BPS * wei_per_gram
        out.append(Flow(year, day, grams, net, fee_wei, fee_day if fee_wei else None))
    return out


def flows_of(rows: Iterable[Sequence[object]]) -> list[Flow]:
    """Flows back from their stored JSON rows: [marketing_year, day, grams, net_wei] and, with a fee,
    [..., fee_wei, fee_day] (wei as strings)."""
    out = []
    for row in rows:
        y, d, g, n = (int(str(x)) for x in row[:4])
        if len(row) == 6:
            out.append(Flow(y, d, g, n, int(str(row[4])), int(str(row[5]))))
        else:
            out.append(Flow(y, d, g, n))
    return out


def discount(day: int, today: int, rate: float) -> float:
    """1 / (1 + rate)^t, t in years from `today`; cash already due counts at face value."""
    t = max(0, day - today) / DAYS_PER_YEAR
    return float((1.0 + rate) ** -t)


def present_value(items: Sequence[Flow], today: int, rate: float) -> int:
    """Sum of the discounted flows in SIM-wei, rounded down (toward minus infinity: it can be < 0)."""
    return math.floor(sum(f.present(today, rate) for f in items))


@dataclass(frozen=True)
class CropValue:
    """One crop's trees valued from one basis, for the report (amounts in SIM)."""

    code: str
    as_of_day: int
    as_of_date: date | None
    marketing_year: int
    value_per_kg: float
    tail_per_kg: float
    trees: int
    mean_value: dict[float, float]  # rate -> mean tree value
    list_price: float | None  # mean asking price of the crop's tree listings, ever
    sale_price: float | None  # mean price the crop's trees changed hands at, ever


def crop_value(
    code: str,
    basis_row: tuple[int, date | None, int, float, float],
    tree_flows: Sequence[Sequence[Flow]],
    rates: Sequence[float],
    list_prices: Sequence[float],
    sale_prices: Sequence[float],
) -> CropValue:
    """`basis_row` = (as_of_day, as_of_date, marketing_year, value_per_kg, tail_per_kg). Values are
    as of the basis day with every flow counted (a buyer before that season's snapshot)."""
    day, when, year, per_kg, tail = basis_row
    n = len(tree_flows)
    return CropValue(
        code=code,
        as_of_day=day,
        as_of_date=when,
        marketing_year=year,
        value_per_kg=per_kg,
        tail_per_kg=tail,
        trees=n,
        mean_value={r: sum(present_value(f, day, r) for f in tree_flows) / n / 1e18 for r in rates},
        list_price=sum(list_prices) / len(list_prices) if list_prices else None,
        sale_price=sum(sale_prices) / len(sale_prices) if sale_prices else None,
    )


def _sim(x: float | None) -> str:
    return "–" if x is None else f"{x:,.0f}".replace(",", ".")


def report_lines(rate: float, max_age: int, rows: Sequence[CropValue]) -> list[str]:
    rates = sorted(rows[0].mean_value) if rows else [rate]
    lines = [
        "# Ağaç değerlemesi (§11.3, ADR-0008)",
        "",
        f"İndirgenmiş beklenen net pay: kg başına değer M6.3 senaryolarındaki λ = 0 bölmesinden, gelecek "
        f"sezonlar aynı reel değerde, ağaç {max_age} yaşına kadar; reel iskonto %{100 * rate:g}. "
        "Değerler o günden önce bilinen veriyle, sezonun hakkı henüz sabitlenmemiş bir alıcı için. "
        "Simülasyon içinde geçerlidir; doğrulanmamış hasat riski kurallarına ve dar fiyat senaryolarına "
        "(M6.3) dayanır.",
        "",
        "| Ürün | Gün (gerçek tarih) | Sezon | kg değeri (E · kötü %10) | Ağaç başına değer "
        + " · ".join(f"%{100 * r:g}" for r in rates)
        + " | İlan fiyatı | Değer / ilan | Satış fiyatı ort. |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        main = r.mean_value.get(rate)
        ratio = "–" if not r.list_price or main is None else f"{main / r.list_price:.1f}×"
        season = f"{r.marketing_year}/{(r.marketing_year + 1) % 100:02d}"
        lines.append(
            f"| {r.code} | {r.as_of_day} ({r.as_of_date or '–'}) | {season} "
            f"| {r.value_per_kg:.1f} · {r.tail_per_kg:.1f} SIM/kg "
            f"| {' · '.join(_sim(r.mean_value[x]) for x in rates)} | {_sim(r.list_price)} | {ratio} "
            f"| {_sim(r.sale_price)} |"
        )
    return lines
