import { useState } from "react";

import { type Band, DayBars, LineChart, StackedBars, seriesColor } from "../components/charts";
import { Badge, Card, Kg, QueryView, Sim, Stat, TableScroll } from "../components/ui";
import type { S } from "../lib/api";
import {
  useDataSources,
  useForecast,
  useHalProducts,
  useMlEvaluation,
  useMoneySupply,
  usePrices,
  useRiskCalendar,
  useStock,
} from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import { formatKg, formatMilliSim, weiToMilliSim } from "../lib/units";
import { useCropName } from "./Seasons";

const GRADE_LABEL: Record<number, string> = { 1: "A", 2: "B", 3: "C" };

const HOLDER_GROUPS = [
  { key: "participants", label: "Yatırımcılar" },
  { key: "producer", label: "Üretici" },
  { key: "hal", label: "Hal bütçesi" },
  { key: "treasury", label: "Hazine (komisyon)" },
  { key: "other", label: "Diğer" },
];

// Where approved produce ended up. Order fixes the color of each outcome on every row.
const STOCK_OUTCOMES = [
  { key: "consumed", label: "Hal'de tüketildi" },
  { key: "circulating", label: "Dolaşımda" },
  { key: "claimable", label: "Talep edilebilir" },
  { key: "wasted", label: "İmha edildi" },
  { key: "lost", label: "Talep edilmeden süresi doldu" },
] as const;

function Checks({ checks }: { checks: S["CheckOut"][] }) {
  return (
    <ul className="space-y-1.5 text-sm">
      {checks.map((c) => (
        <li key={c.name} className="flex items-start gap-2">
          <span
            className="mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white"
            style={{ background: c.ok ? "var(--color-status-good)" : "var(--color-status-critical)" }}
            aria-hidden
          >
            {c.ok ? "✓" : "✗"}
          </span>
          <span>
            <span className="font-medium">{c.ok ? "Tutarlı" : "Tutarsız"}:</span> {c.name}
            <span className="block font-mono text-xs text-stone-500">{c.detail}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

function MoneySection({ money }: { money: S["MoneySupplyOut"] }) {
  const values = Object.fromEntries(
    HOLDER_GROUPS.map((g) => [g.key, weiToMilliSim(money.held_by_group[g.key] ?? "0")]),
  );
  return (
    <Card title="SIM para arzı">
      <p className="mb-4 text-sm text-stone-600">
        SIM yalnızca gerekçeli mint ile oluşur ve sistemden çıkmaz; satışlar sadece el değiştirir.
      </p>
      <StackedBars rows={[{ label: "Kimde", values }]} segments={HOLDER_GROUPS} format={formatMilliSim} />
      <TableScroll>
        <table className="table mt-4">
          <thead>
            <tr>
              <th>Mint gerekçesi</th>
              <th className="text-right">Miktar</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(money.minted_by_reason).map(([reason, wei]) => (
              <tr key={reason}>
                <td>{reason}</td>
                <td className="text-right">
                  <Sim wei={wei} />
                </td>
              </tr>
            ))}
            {HOLDER_GROUPS.filter((g) => money.held_by_group[g.key]).map((g) => (
              <tr key={g.key} className="text-stone-600">
                <td>Elde · {g.label}</td>
                <td className="text-right">
                  <Sim wei={money.held_by_group[g.key] ?? "0"} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
    </Card>
  );
}

function StockSection({ stock }: { stock: S["StockOut"] }) {
  const cropName = useCropName();
  const rows = stock.by_crop.map((c) => ({
    label: cropName(c.crop_id),
    values: Object.fromEntries(STOCK_OUTCOMES.map((o) => [o.key, c.stock[o.key]])),
  }));
  const scale = Math.max(1, ...stock.by_crop.map((c) => c.stock.approved));
  return (
    <Card title="Ürün stoku: onaylanan hasat nereye gitti?">
      {rows.length === 0 ? (
        <p className="py-6 text-center text-sm text-stone-500">Henüz onaylanmış hasat yok.</p>
      ) : (
        <>
          <StackedBars rows={rows} segments={[...STOCK_OUTCOMES]} format={(g) => formatKg(g)} scale={scale} />
          <TableScroll>
            <table className="table mt-4">
              <thead>
                <tr>
                  <th>Ürün</th>
                  <th className="text-right">Onaylanan</th>
                  {STOCK_OUTCOMES.map((o) => (
                    <th key={o.key} className="text-right">
                      {o.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {stock.by_crop.map((c) => (
                  <tr key={c.crop_id}>
                    <td>{cropName(c.crop_id)}</td>
                    <td className="text-right">
                      <Kg grams={c.stock.approved} />
                    </td>
                    {STOCK_OUTCOMES.map((o) => (
                      <td key={o.key} className="text-right">
                        <Kg grams={c.stock[o.key]} />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
        </>
      )}
    </Card>
  );
}

function PriceSection({ prices }: { prices: S["PricesOut"] }) {
  const cropName = useCropName();
  const { shortDay } = useSimCalendar();
  const crops = [
    ...new Set([...prices.series.map((s) => s.crop_id), ...prices.hal_daily.map((d) => d.crop_id)]),
  ];
  const [crop, setCrop] = useState<number>();
  const selected = crop ?? crops[0];
  const series = prices.series
    .filter((s) => s.crop_id === selected)
    .sort((a, b) => a.grade - b.grade)
    .map((s) => ({
      label: `${GRADE_LABEL[s.grade] ?? s.grade} kalite`,
      // wei per gram -> milli-SIM per kg (integer): wei/g * 1000 g/kg / 1e15 wei per milli-SIM
      points: s.points.map((p) => ({ x: p.day, y: weiToMilliSim(BigInt(p.price_per_gram) * 1000n) })),
    }));
  const sourceDays = new Map<string, number>();
  for (const s of prices.series.filter((x) => x.crop_id === selected && x.grade === 1)) {
    for (const p of s.points) sourceDays.set(p.source, (sourceDays.get(p.source) ?? 0) + 1);
  }
  const halDays = prices.hal_daily
    .filter((d) => d.crop_id === selected)
    .map((d) => ({ x: d.day, y: d.grams }));
  const forecast = useForecast(selected);
  const band = forecast.data ? forecastBand(forecast.data) : undefined;

  return (
    <Card
      title="Fiyatlar ve Hal alımları"
      actions={
        crops.length > 0 && (
          <select className="input w-auto" value={selected} onChange={(e) => setCrop(Number(e.target.value))}>
            {crops.map((c) => (
              <option key={c} value={c}>
                {cropName(c)}
              </option>
            ))}
          </select>
        )
      }
    >
      {crops.length === 0 ? (
        <p className="py-6 text-center text-sm text-stone-500">
          Fiyat serisi simülasyonla oluşur: <code className="font-mono">citrus simulate</code>.
        </p>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          <div>
            <div className="label">Referans fiyat (SIM/kg)</div>
            <LineChart series={series} band={band} formatY={(v) => formatMilliSim(v)} formatX={shortDay} />
            <PriceSourceNote days={sourceDays} />
            {forecast.data && <ForecastNote forecast={forecast.data} />}
          </div>
          <div>
            <div className="label">Hal'in günlük alımı (kg)</div>
            <DayBars points={halDays} formatY={(g) => formatKg(g)} formatX={shortDay} label="Hal alımı" />
          </div>
        </div>
      )}
    </Card>
  );
}

function HalSection({ products }: { products: S["HalProductOut"][] }) {
  const cropName = useCropName();
  const { shortDay } = useSimCalendar();
  if (products.length === 0) return null;
  return (
    <Card title="Hal bugün">
      <TableScroll>
        <table className="table">
          <thead>
            <tr>
              <th>Ürün</th>
              <th>Kalite</th>
              <th className="text-right">Referans</th>
              <th className="text-right">Bugün alınan / kota</th>
              <th className="text-right">Kota dolunca fiyat</th>
              <th>Referansın kaynağı</th>
            </tr>
          </thead>
          <tbody>
            {products.map((p) => (
              <tr key={`${p.crop_id}-${p.grade}`}>
                <td>{cropName(p.crop_id)}</td>
                <td>{GRADE_LABEL[p.grade] ?? p.grade}</td>
                <td className="text-right">
                  {formatMilliSim(weiToMilliSim(BigInt(p.ref_price_per_gram) * 1000n))}/kg
                </td>
                <td className="text-right">
                  <Kg grams={p.bought_today} /> / <Kg grams={p.daily_limit_grams} />
                </td>
                <td className="text-right">%{100 - p.slope_bps / 100}</td>
                <td>
                  {p.ref_source_day != null ? (
                    <span title={p.ref_source_hash ?? undefined}>
                      İmzalı feed · {shortDay(p.ref_source_day)} ·{" "}
                      <code className="font-mono text-xs">{p.ref_source_hash?.slice(0, 10)}…</code>
                    </span>
                  ) : (
                    <span className="text-stone-500">Yönetici (elle)</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
    </Card>
  );
}

const SOURCE_LABEL: Record<string, string> = {
  halgov: "gerçek hal verisi",
  "model-fill": "mevsim dışı, modelle doldurulmuş",
};

/** Where the selected crop's reference prices come from (ADR-0003). */
function PriceSourceNote({ days }: { days: Map<string, number> }) {
  const total = [...days.values()].reduce((a, b) => a + b, 0);
  if (total === 0) return null;
  const parts = [...days.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([source, n]) => `%${Math.round((100 * n) / total)} ${SOURCE_LABEL[source] ?? "sentetik model"}`);
  const real = days.has("halgov");
  return (
    <p className="mt-2 text-xs text-stone-500">
      Kaynak: {parts.join(", ")}.
      {real &&
        " Gerçek fiyatlar hal.gov.tr haftalık ortalamasıdır, Ekim 2026 TL'sine çevrilmiştir (1 SIM = 1 TL)."}
    </p>
  );
}

// wei per gram -> milli-SIM per kg (integer), as for the observed series
const milliSimPerKg = (weiPerGram: string) => weiToMilliSim(BigInt(weiPerGram) * 1000n);

/** The grade-B forecast fan: from the origin week's price to the 1/4/8-week 80% intervals. */
function forecastBand(f: S["ForecastOut"]): Band | undefined {
  if (!f.available || f.origin_day == null || f.origin_price_per_gram == null) return undefined;
  const origin = milliSimPerKg(f.origin_price_per_gram);
  return {
    label: "B kalite tahmini (%80 aralık)",
    color: seriesColor(1),
    points: [
      { x: f.origin_day, lo: origin, mid: origin, hi: origin },
      ...(f.points ?? []).map((p) => ({
        x: p.target_day,
        lo: milliSimPerKg(p.q10),
        mid: milliSimPerKg(p.q50),
        hi: milliSimPerKg(p.q90),
      })),
    ],
  };
}

const FAMILY_LABEL: Record<string, string> = {
  naive_last: "Naif: geçen hafta",
  naive_seasonal: "Naif: mevsimsel değişim",
  naive_last_year: "Naif: geçen yılın aynı haftası",
  ridge: "Ridge regresyon",
  catboost: "CatBoost",
  catboost_raw: "CatBoost (ham aralık)",
  ridge_resid: "Ridge (mevsimsel naif üstüne)",
  catboost_resid: "CatBoost (mevsimsel naif üstüne)",
  catboost_resid_raw: "CatBoost artık (ham aralık)",
  combo: "Kombinasyon (naif + Ridge + CatBoost)",
};

const FORECAST_REASON: Record<string, string> = {
  no_evaluation: "Henüz tahmin modeli yok: citrus ml run.",
  synthetic_prices:
    "Simülasyon sentetik fiyatla çalışıyor; tahmin yalnızca gerçek veriyle (replay/bootstrap) gösterilir.",
  no_price: "Bu gün için fiyat yok.",
  off_season: "Mevsim dışı: son iki haftada bu ürünün mevsim içi fiyatı yok.",
  no_forecast: "Bu hafta için tahmin yok.",
};

function ForecastNote({ forecast }: { forecast: S["ForecastOut"] }) {
  if (!forecast.available) {
    return (
      <p className="mt-1 text-xs text-stone-500">
        Tahmin: {FORECAST_REASON[forecast.reason ?? ""] ?? "gösterilemiyor."}
      </p>
    );
  }
  const points = forecast.points ?? [];
  const first = points[0];
  const families = [...new Set(points.map((p) => FAMILY_LABEL[p.family] ?? p.family))];
  return (
    <p className="mt-1 text-xs text-stone-500">
      Tahmin ({points.map((p) => p.horizon).join("/")} hafta): {families.join(", ")};{" "}
      {first ? `${first.cutoff} tarihine kadarki veriyle eğitildi, ` : ""}
      {forecast.origin_week} haftasına kadar bilinen fiyattan. Kesikli çizgi medyan, alan %80 aralık. Karar
      desteğidir, garanti değildir.
    </p>
  );
}

const pct = (v: number) => `%${(100 * v).toFixed(0)}`;
const signed = (v: number | null | undefined) =>
  v == null ? "—" : `${v >= 0 ? "+" : ""}${(100 * v).toFixed(0)}%`;

/** Selected model per horizon with its test-period scores against the naive "last week" forecast. */
function ForecastModels({ ev }: { ev: S["MlEvaluationOut"] | null }) {
  if (!ev) {
    return (
      <Card title="Fiyat tahmini modelleri">
        <p className="text-sm text-stone-500">
          Henüz değerlendirme yok: <code className="font-mono">citrus ml run</code>.
        </p>
      </Card>
    );
  }
  const pick = (family: string, horizon: number, period: string) =>
    ev.metrics.find(
      (m) => m.family === family && m.horizon === horizon && m.period === period && m.crop === "ALL",
    );
  const horizons = Object.keys(ev.selected)
    .map(Number)
    .sort((a, b) => a - b);
  const test = ev.periods.test ?? [];
  return (
    <Card title="Fiyat tahmini modelleri">
      <TableScroll>
        <table className="table">
          <thead>
            <tr>
              <th>Ufuk</th>
              <th>Seçilen model</th>
              <th className="text-right">MAE (TL/kg)</th>
              <th className="text-right">MAPE</th>
              <th className="text-right">Naife göre</th>
              <th className="text-right">%80 kapsama</th>
              <th className="text-right">En iyi test MAE</th>
            </tr>
          </thead>
          <tbody>
            {horizons.map((h) => {
              const family = ev.selected[String(h)] ?? "";
              const m = pick(family, h, "test");
              const best = ev.metrics
                .filter(
                  (x) =>
                    x.horizon === h && x.period === "test" && x.crop === "ALL" && !x.family.endsWith("_raw"),
                )
                .sort((a, b) => a.mae - b.mae)[0];
              return (
                <tr key={h}>
                  <td>{h} hafta</td>
                  <td>{FAMILY_LABEL[family] ?? family}</td>
                  <td className="text-right">{m ? m.mae.toFixed(2) : "—"}</td>
                  <td className="text-right">{m ? `%${m.mape.toFixed(1)}` : "—"}</td>
                  <td className="text-right">{signed(m?.skill)}</td>
                  <td className="text-right">{m ? pct(m.coverage80) : "—"}</td>
                  <td className="text-right">
                    {best ? `${FAMILY_LABEL[best.family] ?? best.family} · ${best.mae.toFixed(2)}` : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </TableScroll>
      <p className="mt-2 text-xs text-stone-500">
        Model, doğrulama döneminin ({(ev.periods.validation ?? []).join("–")}) hatasına göre seçilir (tek bir
        model kombinasyonu %2'den fazla geçmiyorsa kombinasyon); tablo test dönemini ({test.join("–")})
        gösterir. "Naife göre": "geçen haftanın fiyatı" tahminine göre hata azalması. Reel Hal fiyatı, Ekim
        2026 TL'si. Değerlendirme #{ev.id}, veri {ev.data_hash.slice(0, 10)}….
      </p>
    </Card>
  );
}

const DATA_SOURCE_LABEL: Record<string, string> = {
  halgov: "Hal fiyatları (hal.gov.tr)",
  antalya: "Antalya Toptancı Hali",
  tcmb: "TÜFE (TCMB)",
  ecb: "Döviz kuru (ECB)",
  usda_psd: "Rekolte ve ihracat (USDA PSD)",
};

const MONTHS = ["Eyl", "Eki", "Kas", "Ara", "Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu"];
const RISK_ROWS: { key: "p_frost" | "p_hard_frost" | "rain_day_share" | "p_heat"; label: string }[] = [
  { key: "p_frost", label: "Don gecesi (≤ 0 °C) olan hafta" },
  { key: "p_hard_frost", label: "Sert don (≤ −2 °C) olan hafta" },
  { key: "rain_day_share", label: "Yağışlı gün (≥ 2 mm)" },
  { key: "p_heat", label: "Sıcak gün (≥ 35 °C) olan hafta" },
];

/** M6.2: monthly means of the weekly climatology, years before the one being played (ADR-0005). */
function RiskCalendar({ cal }: { cal: S["RiskCalendarOut"] }) {
  if (!cal.available) {
    return (
      <Card title="Hava riski takvimi">
        <p className="text-sm text-stone-500">
          Sentetik havada takvim yok; gerçek hava oynatan bir senaryoda (kumluca-100) görünür.
        </p>
      </Card>
    );
  }
  const weeks = cal.weeks ?? [];
  const byMonth = MONTHS.map((_, m) => weeks.filter((w) => (new Date(w.start).getUTCMonth() + 4) % 12 === m));
  const mean = (ws: typeof weeks, key: (typeof RISK_ROWS)[number]["key"]) =>
    ws.length ? ws.reduce((a, w) => a + w[key], 0) / ws.length : 0;
  return (
    <Card title={`Hava riski takvimi · ${cal.location}`} actions={<Badge tone="amber">Klimatoloji</Badge>}>
      <TableScroll>
        <table className="table text-xs">
          <thead>
            <tr>
              <th />
              {MONTHS.map((m) => (
                <th key={m} className="text-center">
                  {m}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {RISK_ROWS.map((row) => (
              <tr key={row.key}>
                <td className="whitespace-nowrap">{row.label}</td>
                {byMonth.map((ws, m) => {
                  const v = mean(ws, row.key);
                  return (
                    <td
                      key={m}
                      className="text-center tabular-nums"
                      style={{ backgroundColor: `rgba(217, 119, 6, ${Math.min(0.6, v)})` }}
                    >
                      {v >= 0.005 ? `%${Math.round(100 * v)}` : "·"}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <p className="mt-2 text-xs text-stone-500">
        {cal.reference_from}/{((cal.reference_from ?? 0) + 1) % 100}–{cal.reference_to}/
        {((cal.reference_to ?? 0) + 1) % 100} sezonlarının ortalaması (oynanan {cal.played_year}/
        {((cal.played_year ?? 0) + 1) % 100} sezonu dahil değil). Kaynak: Open-Meteo ERA5 ızgarası; vadi
        tabanındaki don bundan sert olabilir. Hasat gününe etkisi sezon sayfasındaki doğrulanmamış kural
        modelinde.
      </p>
    </Card>
  );
}

function sourceLabel(source: string): string {
  if (source.startsWith("openmeteo:")) return `Hava · ${source.slice("openmeteo:".length)}`;
  if (source.startsWith("openmeteo_hourly:"))
    return `Saatlik hava · ${source.slice("openmeteo_hourly:".length)}`;
  return DATA_SOURCE_LABEL[source] ?? source;
}

const SEVERITY_LABEL: Record<string, string> = { critical: "kritik", warning: "uyarı", info: "bilgi" };

function DataSection({ data }: { data: S["DataSourcesOut"] }) {
  const empty = data.sources.every((s) => s.rows === 0);
  return (
    <Card title="Gerçek veri: kaynaklar ve kalite">
      {empty ? (
        <p className="py-4 text-sm text-stone-500">
          Henüz gerçek veri yok. <code className="font-mono">citrus data fetch all</code> ve{" "}
          <code className="font-mono">citrus data ingest</code> ile indirilir.
        </p>
      ) : (
        <>
          <TableScroll>
            <table className="table">
              <thead>
                <tr>
                  <th>Kaynak</th>
                  <th>Kapsam</th>
                  <th className="text-right">Veri olan gün</th>
                  <th className="text-right">Satır</th>
                  <th className="text-right">En uzun boşluk</th>
                  <th>Sorunlar</th>
                </tr>
              </thead>
              <tbody>
                {data.sources.map((s) => (
                  <tr key={s.source}>
                    <td>{sourceLabel(s.source)}</td>
                    <td>{s.first_day ? `${s.first_day} → ${s.last_day}` : "—"}</td>
                    <td className="text-right">{s.days_with_data.toLocaleString("tr-TR")}</td>
                    <td className="text-right">{s.rows.toLocaleString("tr-TR")}</td>
                    <td className="text-right">{s.longest_gap_days} gün</td>
                    <td>
                      {Object.entries(s.issues)
                        .map(([sev, n]) => `${n} ${SEVERITY_LABEL[sev] ?? sev}`)
                        .join(", ") || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          {data.issues.length > 0 && (
            <details className="mt-3 text-sm">
              <summary className="cursor-pointer text-stone-600">Doğrulama kuralına takılan satırlar</summary>
              <ul className="mt-2 space-y-1">
                {data.issues.map((i) => (
                  <li key={`${i.source}-${i.rule}-${i.severity}`}>
                    {sourceLabel(i.source)}: <code className="font-mono">{i.rule}</code> ×{" "}
                    {i.count.toLocaleString("tr-TR")} ({SEVERITY_LABEL[i.severity] ?? i.severity})
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
      <ul className="mt-3 space-y-0.5 text-xs text-stone-500">
        {data.attributions.map((a) => (
          <li key={a}>{a}</li>
        ))}
      </ul>
    </Card>
  );
}

export function Analytics() {
  const money = useMoneySupply();
  const stock = useStock();
  const prices = usePrices();
  const hal = useHalProducts();
  const data = useDataSources();
  const ml = useMlEvaluation();
  const riskCalendar = useRiskCalendar();
  const allChecks = [...(money.data?.checks ?? []), ...(stock.data?.checks ?? [])];
  return (
    <>
      <h1>Analiz</h1>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Toplam SIM arzı" value={money.data ? <Sim wei={money.data.total_minted} /> : "…"} />
        <Stat
          label="Hal bütçesi"
          value={money.data ? <Sim wei={money.data.held_by_group.hal ?? "0"} /> : "…"}
        />
        <Stat label="Onaylanan hasat" value={stock.data ? <Kg grams={stock.data.total.approved} /> : "…"} />
        <Stat label="Hal'de tüketilen" value={stock.data ? <Kg grams={stock.data.total.consumed} /> : "…"} />
      </div>
      <Card title="Tutarlılık kontrolleri">
        {allChecks.length === 0 ? (
          <p className="text-sm text-stone-500">Yükleniyor…</p>
        ) : (
          <Checks checks={allChecks} />
        )}
      </Card>
      <QueryView query={stock}>{(s) => <StockSection stock={s} />}</QueryView>
      <QueryView query={money}>{(m) => <MoneySection money={m} />}</QueryView>
      <QueryView query={prices}>{(p) => <PriceSection prices={p} />}</QueryView>
      <QueryView query={ml}>{(e) => <ForecastModels ev={e} />}</QueryView>
      <QueryView query={riskCalendar}>{(c) => <RiskCalendar cal={c} />}</QueryView>
      <QueryView query={hal}>{(h) => <HalSection products={h} />}</QueryView>
      <QueryView query={data}>{(d) => <DataSection data={d} />}</QueryView>
    </>
  );
}
