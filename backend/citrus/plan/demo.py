"""A synthetic recommendation for seasons without real data (E2E and demos only, M6.4).

The M1 scenario has no real prices or weather, so the decision panel would stay empty. This builds a
small deterministic scenario matrix, runs the same LP and stores it with `source = "demo"`; the web
app labels it "Gösterim verisi". Never written by the simulation.
"""

from decimal import Decimal
from typing import Any

import numpy as np

from citrus.plan import cvar
from citrus.plan.recommend import MODEL_VERSION, lam_key

SCENARIOS = 20


def demo_rows(
    crop_id: int, marketing_year: int, first: int, last: int
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    m = last - first + 1
    x = np.linspace(0.0, 1.0, m)
    price = 20.0 + 6.0 * x  # rises through the window
    survival = 1.0 - 0.25 * np.clip(x - 0.6, 0.0, None) / 0.4  # late fruit drops
    rng = np.random.default_rng(0)
    shock = rng.normal(0.0, 0.08, size=(SCENARIOS, 1)) * (1.0 + x)  # later days are riskier
    frost = np.where(rng.random((SCENARIOS, 1)) < 0.1, 1.0 - 0.5 * (x > 0.5), 1.0)
    r = price * survival * np.exp(shock) * frost
    stats = cvar.day_stats(r, None, np.broadcast_to(survival * frost, r.shape))
    splits = {}
    for split in cvar.frontier(r):
        keep = np.flatnonzero(split.x >= 0.001)
        total = float(split.x[keep].sum())
        splits[lam_key(split.lam)] = {
            "days": [[first + int(i), round(float(split.x[i]) / total, 6)] for i in keep],
            "mean": round(split.mean, 6),
            "tail": round(split.tail, 6),
        }
    key = {"crop_id": crop_id, "marketing_year": marketing_year}

    def dec(v: float) -> Decimal:
        return Decimal(f"{v:.6f}")

    rec = {
        **key,
        "as_of_day": 0,
        "as_of_date": None,
        "window_start_day": first,
        "model_version": MODEL_VERSION,
        "input_hash": "0x" + "0" * 64,
        "source": "demo",
        "scenarios": SCENARIOS,
        "weather_from": None,
        "weather_to": None,
        "price_years": [],
        "alpha": Decimal("0.9"),
        "splits": splits,
    }
    days = [
        {
            **key,
            "day": first + s.index,
            "mean": dec(s.mean),
            "tail90": dec(s.tail90),
            "tail95": dec(s.tail95),
            "p_loss": dec(s.p_loss),
            "price_b": dec(float(price[s.index])),
            "survival": dec(float(survival[s.index])),
            "quality": dec(1.0),
            "p_rain": dec(0.0),
        }
        for s in stats
    ]
    return rec, days
