"""Text reports of `citrus risk sensitivity` and `citrus risk calendar`."""

from dataclasses import dataclass

from citrus.risk.calendar import WeekRisk
from citrus.risk.sensitivity import SobolResult, TornadoBar


@dataclass(frozen=True)
class CropSensitivity:
    code: str
    profile: str
    years: tuple[int, ...]
    baseline: float  # outcome at the default parameters
    bars: list[TornadoBar]
    sobol: SobolResult


def sensitivity_lines(results: list[CropSensitivity]) -> list[str]:
    lines = [
        "# Hasat riski: duyarlılık analizi (citrus risk sensitivity)",
        "",
        "Çıktı: hasat pencereye eşit dağıtıldığında korunan kalite ağırlıklı pay (1 = kayıp yok, hepsi A),",
        "geçmiş yılların ortalaması. Tornado: parametre tek başına aralığının iki ucuna çekilir.",
        "Sobol: S1 tek başına, ST etkileşimlerle birlikte açıklanan varyans payı.",
    ]
    for r in results:
        lines += [
            "",
            f"## {r.code} ({r.profile}), {r.years[0]}/{(r.years[0] + 1) % 100:02d}–"
            f"{r.years[-1]}/{(r.years[-1] + 1) % 100:02d}, varsayılanda {r.baseline:.3f}",
            "",
            "| Parametre | Aralık | Alt uçta | Üst uçta | Salınım | S1 | ST |",
            "|---|---|---|---|---|---|---|",
        ]
        idx = {n: i for i, n in enumerate(r.sobol.names)}
        for b in r.bars:
            i = idx.get(b.name)
            s1 = "—" if i is None else f"{r.sobol.first[i]:.2f}"
            st = "—" if i is None else f"{r.sobol.total[i]:.2f}"
            lines.append(
                f"| {b.name} | {b.low:g} … {b.high:g} | {b.at_low:.3f} | {b.at_high:.3f} "
                f"| {b.swing:.3f} | {s1} | {st} |"
            )
        lines.append(f"\nSobol: {r.sobol.evaluations} değerlendirme, çıktı varyansı {r.sobol.variance:.2e}.")
    return lines


def calendar_lines(location: str, years: list[int], weeks: list[WeekRisk]) -> list[str]:
    lines = [
        f"# Hava riski takvimi: {location}, {years[0]}/{(years[0] + 1) % 100:02d}–"
        f"{years[-1]}/{(years[-1] + 1) % 100:02d}",
        "",
        "| Hafta (1 Eyl'den) | Don <= 0 °C | Don <= -2 °C | Yağışlı gün | Sıcak >= 35 °C |",
        "|---|---|---|---|---|",
    ]
    for w in weeks:
        lines.append(
            f"| {w.week + 1} | %{100 * w.p_frost:.0f} | %{100 * w.p_hard_frost:.0f} "
            f"| %{100 * w.rain_day_share:.0f} | %{100 * w.p_heat:.0f} |"
        )
    return lines
