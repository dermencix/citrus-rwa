"""Recomputes a published feed price from its evidence document alone (plus the CPI table), the way
an outside reader would: weekly VWAP of the evidence rows, deflated to the base month, SIM-wei/g,
then the grade conversion. Deliberately independent of `citrus.data.series`."""

from datetime import date, timedelta
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from citrus.simulation.scenario import Grade, ScenarioV2


def recompute_prices(payload: dict[str, Any], cpi: dict[date, Decimal], sc: ScenarioV2) -> dict[str, str]:
    """Grade -> SIM-wei/g as the evidence's `prices_wei_per_gram` should say (a `halgov` report)."""
    assert payload["kind"] == "halgov" and payload["rows"]
    week = date.fromisoformat(payload["week"])
    value, volume = Decimal(0), Decimal(0)
    for trade_date, _product, _variety, _kind, price, vol, _raw_file in payload["rows"]:
        assert week <= date.fromisoformat(trade_date) <= week + timedelta(days=6)
        if price == "None" or vol == "None" or Decimal(vol) <= 0:
            continue
        value += Decimal(price) * Decimal(vol)
        volume += Decimal(vol)
    nominal = value / volume
    base = date.fromisoformat(payload["base_month"]).replace(day=1)
    month = (week + timedelta(days=3)).replace(day=1)
    index = cpi[month] if month in cpi else cpi[max(cpi)]  # a month without CPI yet carries the last
    real = (nominal * cpi[base] / index).quantize(Decimal("0.0001"))
    assert str(nominal.quantize(Decimal("0.0001"))) == payload["nominal_tl_per_kg"]
    assert str(real) == payload["real_tl_per_kg"]
    mult = Decimal(str(sc.price_multiplier))
    b_wei = int((real * mult * 10**18 / 1000).to_integral_value(ROUND_FLOOR))
    factors = sc.hal.grade_factors_bps
    return {str(g): str(max(1, b_wei * factors[g] // factors[Grade.B.value])) for g in sorted(factors)}
