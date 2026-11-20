"""First AI datasets (research note §6): CSV files plus a Markdown data card each, written to
`data/datasets/`. Rebuilt from the database on every run; never committed (ADR-0003)."""

import csv
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.data.series import SeasonFeatures, season_features, weather_factor, weekly_real_prices
from citrus.data.sources import antalya, halgov, openmeteo
from citrus.data.specs import MarketSeriesSpec, PriceSourceSpec, WeatherRule
from citrus.db.models import MarketPrice, WeatherDaily

SPLIT = "Zamansal bölme: eğitim ≤ 2023, doğrulama 2024, test 2025. Rastgele bölme sızıntı yaratır."
LICENCE_HALGOV = (
    "Ticaret Bakanlığı HKS fiyat istatistikleri (hal.gov.tr). Açık bir lisans metni yok; "
    "yalnızca yerelde, ticari olmayan öğrenme amacıyla kullanılır, paylaşılmaz."
)
LICENCE_WEATHER = f"{openmeteo.ATTRIBUTION}. Atıf zorunlu."


@dataclass(frozen=True)
class CropSeries:
    code: str
    name: str
    spec: MarketSeriesSpec
    note: str | None = None  # the scenario's `market_note`: why this series stands for the crop


@dataclass
class Dataset:
    name: str
    title: str
    grain: str
    source: str
    licence: str
    columns: dict[str, str]
    rows: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    target: str | None = None

    def write(self, out: Path) -> None:
        out.mkdir(parents=True, exist_ok=True)
        with (out / f"{self.name}.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(self.columns))
            writer.writeheader()
            for row in self.rows:
                writer.writerow({k: "" if row.get(k) is None else row[k] for k in self.columns})
        (out / f"{self.name}.md").write_text(self.card(), encoding="utf-8")

    def card(self) -> str:
        days = [r[k] for r in self.rows for k in ("trade_date", "week", "day") if isinstance(r.get(k), date)]
        span = f"{min(days)} → {max(days)}" if days else "—"
        lines = [
            f"# {self.title} (`{self.name}.csv`)",
            "",
            f"- **Üretildi:** {datetime.now(UTC):%Y-%m-%d %H:%M} UTC, `citrus data build`",
            f"- **Tanecik:** {self.grain}",
            f"- **Satır:** {len(self.rows)}; **kapsam:** {span}",
            f"- **Kaynak:** {self.source}",
            f"- **Lisans / kullanım:** {self.licence}",
        ]
        if self.target:
            lines.append(f"- **Hedef değişken:** {self.target}")
        lines += ["", "## Sütunlar", "", "| Sütun | Anlamı |", "|---|---|"]
        lines += [f"| `{k}` | {v} |" for k, v in self.columns.items()]
        if self.notes:
            lines += ["", "## Bilinen sorunlar ve notlar", ""]
            lines += [f"- {n}" for n in self.notes]
        return "\n".join(lines) + "\n"


def prices_daily(s: Session) -> Dataset:
    ds = Dataset(
        name="prices_daily",
        title="Günlük hal fiyatları (ham, nominal)",
        grain="işlem günü × ürün × cins × üretim türü",
        source=f"hal.gov.tr bülteni (bülten günü D, işlemler D−1); {halgov.URL}",
        licence=LICENCE_HALGOV,
        columns={
            "trade_date": "İşlem günü (bülten gününden bir önce)",
            "product": "Ürün adı (HKS)",
            "variety": 'Ürün cinsi (HKS); "DİĞER" baskın',
            "kind": "conventional / good_practice / organic",
            "avg_price_tl": "Ortalama fiyat, nominal TL/kg",
            "volume_kg": "İşlem hacmi, kg",
            "excluded": "1 = aykırı değer (önceki 30 günün medyanının 5 katı dışı), serilere girmez",
        },
        notes=[
            "Türkiye geneli ortalamadır; Antalya/Kumluca'ya özel değildir.",
            "Fiyatlar nominal TL; yıllar arası karşılaştırma için `prices_weekly_real` kullanın.",
            "Hacmi 0 olan, birimi Kg olmayan ve fiyatı ≤ 0 olan satırlar ingest'te dışarıda bırakıldı "
            "(`data_issues`).",
            SPLIT,
        ],
    )
    q = (
        select(
            MarketPrice.trade_date,
            MarketPrice.product,
            MarketPrice.variety,
            MarketPrice.kind,
            MarketPrice.avg_price,
            MarketPrice.volume,
            MarketPrice.excluded,
        )
        .where(MarketPrice.source == halgov.SOURCE)
        .order_by(MarketPrice.trade_date, MarketPrice.product, MarketPrice.variety, MarketPrice.kind)
    )
    for day, product, variety, kind, price, volume, excluded in s.execute(q):
        ds.rows.append(
            {
                "trade_date": day,
                "product": product,
                "variety": variety,
                "kind": kind,
                "avg_price_tl": price,
                "volume_kg": volume,
                "excluded": int(excluded),
            }
        )
    return ds


def prices_weekly_real(s: Session, crops: Sequence[CropSeries], prices: PriceSourceSpec) -> Dataset:
    ds = Dataset(
        name="prices_weekly_real",
        title="Haftalık reel hal fiyatı (senaryo ürünleri)",
        grain="hafta (pazartesi) × senaryo ürünü",
        source="`prices_daily` (aykırı değerler hariç) + TÜFE (TCMB, zincirlenmiş aylık değişim)",
        licence=LICENCE_HALGOV,
        target="`real_tl_per_kg` (fiyat tahmini)",
        columns={
            "crop": "Senaryo ürün kodu",
            "week": "Haftanın pazartesisi",
            "nominal_tl_per_kg": "Hacim ağırlıklı ortalama, nominal TL/kg",
            "real_tl_per_kg": f"Aynı fiyat, {prices.base_month:%Y-%m} TL'si ile (1 SIM = 1 bu TL)",
            "volume_t": "Haftalık işlem hacmi, ton",
            "trade_days": "Satırı olan işlem günü sayısı",
            "in_season": f"1 = haftalık hacim ≥ {prices.min_weekly_volume_t} t",
            "cpi_carried": "1 = ayın TÜFE'si henüz yayınlanmamış, son endeks kullanıldı",
        },
        notes=[
            "Ürün ↔ HKS satırı eşlemesi senaryodaki `market_series` alanındadır.",
            "Mevsim dışı haftalarda hacim küçüktür ve fiyat gürültülüdür; "
            "modelde `in_season = 1` filtreleyin.",
            SPLIT,
        ],
    )
    # Which market each crop's prices stand for, so a reader never takes a proxy for the crop's own.
    for crop in crops:
        line = f"`{crop.code}` ({crop.name}): {crop.spec.describe()}."
        ds.notes.append(line + (f" {crop.note}" if crop.note else ""))
    for crop in crops:
        for p in weekly_real_prices(
            s, crop.spec, base_month=prices.base_month, min_weekly_volume_t=prices.min_weekly_volume_t
        ):
            ds.rows.append(
                {
                    "crop": crop.code,
                    "week": p.week,
                    "nominal_tl_per_kg": p.nominal,
                    "real_tl_per_kg": p.real,
                    "volume_t": (p.volume_kg / 1000).quantize(Decimal("0.001")),
                    "trade_days": p.days,
                    "in_season": int(p.in_season),
                    "cpi_carried": int(p.cpi_carried),
                }
            )
    return ds


def weather_daily(s: Session) -> Dataset:
    ds = Dataset(
        name="weather_daily",
        title="Günlük hava (reanaliz)",
        grain="gün × konum",
        source=f"Open-Meteo Historical API ({openmeteo.URL})",
        licence=LICENCE_WEATHER,
        columns={
            "location": "kumluca / finike",
            "day": "Gün (Europe/Istanbul)",
            "tmax_c": "En yüksek sıcaklık, °C (2 m)",
            "tmin_c": "En düşük sıcaklık, °C (2 m)",
            "precipitation_mm": "Günlük yağış, mm",
            "et0_mm": "FAO referans evapotranspirasyon, mm",
        },
        notes=[
            "Reanaliz ızgara hücresi ortalamasıdır (ERA5 ≈ 25 km, ERA5-Land ≈ 9 km); "
            "dar kıyı şeridinde yerel donu "
            "olduğundan hafif gösterebilir. Mutlak eşiklerden çok yıllar arası farklar için güvenilirdir.",
        ],
    )
    q = select(
        WeatherDaily.location,
        WeatherDaily.day,
        WeatherDaily.tmax,
        WeatherDaily.tmin,
        WeatherDaily.precipitation,
        WeatherDaily.et0,
    ).order_by(WeatherDaily.location, WeatherDaily.day)
    for loc, day, tmax, tmin, p, et0 in s.execute(q):
        ds.rows.append(
            {
                "location": loc,
                "day": day,
                "tmax_c": tmax,
                "tmin_c": tmin,
                "precipitation_mm": p,
                "et0_mm": et0,
            }
        )
    return ds


def season_features_dataset(s: Session, locations: Iterable[str], years: range, rule: WeatherRule) -> Dataset:
    ds = Dataset(
        name="season_features",
        title="Sezon hava özellikleri ve kural tabanlı verim faktörü",
        grain="pazarlama yılı × konum (2026 = 2026/27 hasadı)",
        source="`weather_daily`",
        licence=LICENCE_WEATHER,
        columns={
            "location": "Konum",
            "year": "Pazarlama yılı Y",
            "frost_days": "Ekim Y – Mart Y+1 arası Tmin < 0 °C gün sayısı",
            "min_tmin_c": "Aynı penceredeki en düşük sıcaklık",
            "flower_heat_days": "Nisan–Mayıs Y arası Tmax ≥ 35 °C gün sayısı",
            "rain_mm": "Ekim Y−1 – Eylül Y yağışı",
            "rain_ratio": "Yağış / 1995–2024 ortalaması",
            "complete": "1 = bütün pencereler eksiksiz",
            "weather_factor": "ADR-0003 kuralıyla verim faktörü [0,6; 1,25]",
        },
        notes=[
            "Verim faktörü bir kuraldır, öğrenilmiş bir model değildir; "
            "katsayılar v0.3'te verimle kalibre edilecek."
        ],
    )
    for loc in locations:
        feats: list[SeasonFeatures] = season_features(s, loc, years)
        for f in feats:
            ds.rows.append(
                {
                    "location": f.location,
                    "year": f.year,
                    "frost_days": f.frost_days,
                    "min_tmin_c": f.min_tmin,
                    "flower_heat_days": f.flower_heat_days,
                    "rain_mm": f.rain_mm,
                    "rain_ratio": f.rain_ratio,
                    "complete": int(f.complete),
                    "weather_factor": round(weather_factor(f, rule), 4),
                }
            )
    return ds


def yield_annual_skeleton() -> Dataset:
    return Dataset(
        name="yield_annual",
        title="Yıllık verim (iskelet, elle doldurulur)",
        grain="yıl × il/ilçe × ürün",
        source="TÜİK MEDAS → Bitkisel Üretim İstatistikleri → Meyveler (https://biruni.tuik.gov.tr/medas/)",
        licence="TÜİK verisi; kaynak gösterilerek kullanılır.",
        target="`yield_kg_per_tree` (verim tahmini; `season_features` ile birleştirilir)",
        columns={
            "year": "Üretim yılı",
            "region": "İl veya ilçe (ör. Antalya, Kumluca, Finike)",
            "product": "Ürün (ör. Portakal, Mandalina)",
            "production_t": "Üretim, ton",
            "bearing_trees": "Meyve veren yaşta ağaç sayısı",
            "yield_kg_per_tree": "Ağaç başına ortalama verim, kg",
        },
        notes=[
            "MEDAS etkileşimli olduğu için otomatik indirilmiyor. Tabloyu MEDAS'tan dışa aktarıp bu CSV'nin "
            "sütunlarına göre doldurun; `citrus data build` dosyayı yalnızca yoksa oluşturur.",
            "~20 yıl × birkaç ürün: basit regresyon için yeterli, derin model için değil.",
        ],
    )


def antalya_hal_daily(s: Session) -> Dataset:
    ds = Dataset(
        name="antalya_hal_daily",
        title="Antalya Toptancı Hali günlük en düşük/en yüksek",
        grain="gün × ürün",
        source=f"Antalya Büyükşehir Belediyesi günlük bülten PDF'i ({antalya.ENDPOINT})",
        licence="Belediye yayını; açık lisans yok. Yalnızca yerelde kullanılır.",
        columns={
            "day": "Bülten günü",
            "product": "Ürün (HKS adına eşlenmiş)",
            "unit": "Fiyatın birimi, bültende yazdığı gibi (Kg, Adet, Bağ)",
            "low_tl": "En düşük, nominal TL / `unit`",
            "high_tl": "En yüksek, nominal TL / `unit`",
            "mid_tl": "(en düşük + en yüksek) / 2, TL / `unit`",
        },
        notes=[
            "Arşiv yalnızca Ağustos 2026'dan başlar; seri bugünden itibaren birikir.",
            "Çeşit, kalite ve hacim yoktur. "
            "Taranmış (metin katmanı olmayan) günler `data_issues`'ta `no_text_layer`.",
        ],
    )
    q = (
        select(
            MarketPrice.trade_date,
            MarketPrice.product,
            MarketPrice.unit,
            MarketPrice.low_price,
            MarketPrice.high_price,
        )
        .where(MarketPrice.source == antalya.SOURCE)
        .order_by(MarketPrice.trade_date, MarketPrice.product)
    )
    units: dict[str, int] = {}
    for day, product, unit, lo, hi in s.execute(q):
        mid = (lo + hi) / 2 if lo is not None and hi is not None else None
        ds.rows.append(
            {"day": day, "product": product, "unit": unit, "low_tl": lo, "high_tl": hi, "mid_tl": mid}
        )
        units[unit] = units.get(unit, 0) + 1
    ds.notes.append(_units_note(units))
    return ds


def _units_note(units: dict[str, int]) -> str:
    """The card states the units the export actually holds: prices are per `unit`, not always per kg."""
    if not units:
        return "Birim: satır yok."
    listed = ", ".join(f"{u} ({n} satır)" for u, n in sorted(units.items()))
    if set(units) == {"Kg"}:
        return f"Birim: yalnızca {listed}; bütün fiyatlar TL/kg."
    return (
        f"Birimler: {listed}. Fiyat `unit` başınadır; TL/kg ile karşılaştırmadan önce "
        "`unit = Kg` satırlarını süzün."
    )


def build_all(
    s: Session,
    out: Path,
    crops: Sequence[CropSeries],
    prices: PriceSourceSpec,
    rule: WeatherRule,
    *,
    weather_years: range = range(1981, date.today().year),
) -> list[Dataset]:
    locations = sorted(set(s.scalars(select(WeatherDaily.location).distinct())))
    built = [
        prices_daily(s),
        prices_weekly_real(s, crops, prices),
        weather_daily(s),
        season_features_dataset(s, locations, weather_years, rule),
        antalya_hal_daily(s),
    ]
    for ds in built:
        ds.write(out)
    skeleton = yield_annual_skeleton()
    if not (out / "yield_annual.csv").exists():
        skeleton.write(out)
    else:
        (out / "yield_annual.md").write_text(skeleton.card(), encoding="utf-8")
    built.append(skeleton)
    return built
