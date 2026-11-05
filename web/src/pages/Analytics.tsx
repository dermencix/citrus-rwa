import { useState } from "react";

import { DayBars, LineChart, StackedBars } from "../components/charts";
import { Card, Kg, QueryView, Sim, Stat, TableScroll } from "../components/ui";
import type { S } from "../lib/api";
import { useHalProducts, useMoneySupply, usePrices, useStock } from "../lib/queries";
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
  const halDays = prices.hal_daily
    .filter((d) => d.crop_id === selected)
    .map((d) => ({ x: d.day, y: d.grams }));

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
            <LineChart series={series} formatY={(v) => formatMilliSim(v)} formatX={shortDay} />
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
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
    </Card>
  );
}

export function Analytics() {
  const money = useMoneySupply();
  const stock = useStock();
  const prices = usePrices();
  const hal = useHalProducts();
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
      <QueryView query={hal}>{(h) => <HalSection products={h} />}</QueryView>
    </>
  );
}
