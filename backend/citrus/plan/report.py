"""Text reports of the harvest plan (ASCII-safe for the Windows console where it matters)."""

from collections.abc import Sequence
from datetime import date

import numpy as np

from citrus.plan import cvar, scenarios


def season_lines(
    crop: str,
    decision: scenarios.Decision,
    sset: scenarios.ScenarioSet,
    stats: Sequence[cvar.DayStat],
    frontier: Sequence[cvar.Split],
    split: cvar.Split,
    dates: Sequence[date],
) -> list[str]:
    lines = [
        f"{crop} {decision.year}/{(decision.year + 1) % 100:02d}: karar {decision.as_of}, "
        f"pencere {dates[0]}..{dates[-1]} ({decision.days} gün)",
        f"senaryo: {len(sset.weather_years)} hava yılı ({sset.weather_years[0]}-{sset.weather_years[-1]}) x "
        f"{len(sset.price_years)} fiyat yılı ({', '.join(map(str, sset.price_years))}) = {sset.r.shape[0]}",
        f"seviye oranları: {', '.join(f'{r:.2f}' for r in sset.ratios)}",
        "",
        "hafta       E[R]  kötü%10  kötü%5  P(kayıp>%10)   (SIM / beklenen kg; haftanın en iyi günü)",
    ]
    for start in range(0, len(stats), 7):
        week = stats[start : start + 7]
        best = max(week, key=lambda s: s.mean)
        lines.append(
            f"{dates[start]}  {best.mean:6.2f}  {best.tail90:7.2f}  {best.tail95:6.2f}  {best.p_loss:11.0%}"
        )
    lines += ["", "lambda   E[R]   kötü%10  gün sayısı (pay >= %5)"]
    for f in frontier:
        lines.append(f"{f.lam:6.2f}  {f.mean:6.2f}  {f.tail:7.2f}  {int(np.sum(f.x >= 0.05))}")
    lines += ["", f"önerilen bölme (lambda {split.lam:g}, alpha {split.alpha:g}):"]
    for i in np.flatnonzero(split.x >= 0.005):
        lines.append(f"  {dates[int(i)]}  {split.x[i]:.0%}")
    return lines
