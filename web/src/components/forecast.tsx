import { type Band, seriesColor } from "./charts";
import { Card, TableScroll } from "./ui";
import type { S } from "../lib/api";
import { weiToMilliSim } from "../lib/units";

// wei per gram -> milli-SIM per kg (integer), as for the observed series
export const milliSimPerKg = (weiPerGram: string) => weiToMilliSim(BigInt(weiPerGram) * 1000n);

/** The grade-B forecast fan: from the origin week's price to the 1/4/8-week 80% intervals. */
export function forecastBand(f: S["ForecastOut"]): Band | undefined {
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

export const FAMILY_LABEL: Record<string, string> = {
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

export const FORECAST_REASON: Record<string, string> = {
  no_evaluation: "Henüz tahmin modeli yok: citrus ml run.",
  synthetic_prices:
    "Simülasyon sentetik fiyatla çalışıyor; tahmin yalnızca gerçek veriyle (replay/bootstrap) gösterilir.",
  no_price: "Bu gün için fiyat yok.",
  off_season: "Mevsim dışı: son iki haftada bu ürünün mevsim içi fiyatı yok.",
  no_forecast: "Bu hafta için tahmin yok.",
};

export function ForecastNote({ forecast }: { forecast: S["ForecastOut"] }) {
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
export function ForecastModels({ ev }: { ev: S["MlEvaluationOut"] | null }) {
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
