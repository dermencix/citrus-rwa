import { useState } from "react";

import { HonestyBadge } from "./HonestyBadge";
import { Badge, Card, Empty, QueryView, Row, Sim, TableScroll } from "./ui";
import type { S } from "../lib/api";
import { useTreeValue } from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import { formatKg, formatSim, weiRatio } from "../lib/units";

const SHOWN_FLOWS = 8;

const pct = (rate: number) => `%${(100 * rate).toLocaleString("tr-TR", { maximumFractionDigits: 1 })}`;
const season = (year: number) => `${year}/${String((year + 1) % 100).padStart(2, "0")}`;
const simKg = (v: number) =>
  `${v.toLocaleString("tr-TR", { maximumFractionDigits: 1, minimumFractionDigits: 1 })} SIM/kg`;

/** Model value over a market price: above 1 the price is below the modelled value. */
export function ValueToPrice({ value, price }: { value: string; price: string | null | undefined }) {
  if (!price || BigInt(price) <= 0n) return null;
  const r = weiRatio(value, price);
  const tone = r >= 1.2 ? "green" : r <= 0.8 ? "amber" : "neutral";
  const text = r.toLocaleString("tr-TR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
  return (
    <span title="Tahmini değer / fiyat: 1'in üstü fiyatın modelin değerinin altında olduğunu gösterir">
      <Badge tone={tone}>Değer / fiyat {text}×</Badge>
    </span>
  );
}

/** Tree value cell for tables: the value and, when there is a price, its ratio to it. */
export function TreeValueCell({ tree, price }: { tree?: S["TreeValueOut"]; price?: string | null }) {
  if (!tree) return <span className="text-stone-400">—</span>;
  return (
    <div className="space-y-1">
      <div>{tree.seasons > 0 ? formatSim(tree.value, 0) : "Kalan hak yok"}</div>
      {tree.seasons > 0 && <ValueToPrice value={tree.value} price={price} />}
    </div>
  );
}

const REASON: Record<string, string> = {
  off: "Bu senaryoda ağaç değerlemesi yok. Değerleme, gerçek fiyat ve hava verisiyle oynanan, `valuation` bölümü olan senaryolarda `citrus simulate` ile hesaplanır.",
};

function Flows({ flows, today }: { flows: S["ValueFlowOut"][]; today: number }) {
  const { formatDay } = useSimCalendar();
  const [all, setAll] = useState(false);
  const shown = all ? flows : flows.slice(0, SHOWN_FLOWS);
  // M11: fixed-fee and hybrid seasons charge a service fee, due on the plan deadline.
  const fees = flows.some((f) => BigInt(f.fee) > 0n);
  return (
    <>
      <TableScroll>
        <table className="table">
          <thead>
            <tr>
              <th>Sezon</th>
              <th>Nakit günü</th>
              <th>Beklenen hasat</th>
              <th>Sahibin payı</th>
              {fees && <th>Hizmet bedeli</th>}
              <th>İskonto</th>
              <th>Bugünkü değer</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((f) => (
              <tr key={f.marketing_year} className={f.included ? undefined : "text-stone-400"}>
                <td>{season(f.marketing_year)}</td>
                <td>{formatDay(f.day)}</td>
                <td>{formatKg(f.grams)}</td>
                <td>{formatSim(f.net, 0)}</td>
                {fees && (
                  <td>
                    {BigInt(f.fee) > 0n
                      ? `−${formatSim(f.fee, 0)}${f.fee_day != null ? ` · ${formatDay(f.fee_day)}` : ""}`
                      : "—"}
                  </td>
                )}
                <td>{f.included ? f.discount.toFixed(3) : "—"}</td>
                <td>
                  {f.included ? (
                    formatSim(f.present, 0)
                  ) : (
                    <span className="text-xs">{f.day < today ? "Geçti" : "Hak sabitlendi (snapshot)"}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      {flows.length > SHOWN_FLOWS && (
        <button type="button" className="mt-2 text-xs text-brand-700" onClick={() => setAll(!all)}>
          {all ? "Daha az göster" : `Bütün ${flows.length} sezonu göster`}
        </button>
      )}
    </>
  );
}

/** Tree detail: discounted expected cash flows next to the tree's market prices (§11.3, ADR-0008). */
export function TreeValuation({ treeId }: { treeId: number }) {
  const query = useTreeValue(treeId);
  const { formatDay } = useSimCalendar();
  return (
    <Card
      title="Değerleme"
      actions={
        <span className="space-x-1">
          <Badge tone="amber">Karar desteği, garanti değil</Badge>
          <HonestyBadge kind="simulation" />
        </span>
      }
    >
      <QueryView query={query}>
        {(v) => {
          if (!v.enabled || !v.tree || !v.basis || v.discount_rate == null) {
            return <Empty>{REASON[v.reason ?? "off"] ?? REASON.off}</Empty>;
          }
          const t = v.tree;
          const b = v.basis;
          const years = b.price_years;
          return (
            <div className="space-y-4">
              <div className="grid gap-6 md:grid-cols-2">
                <dl className="space-y-2 text-sm">
                  <Row label={`Tahmini değer (${pct(v.discount_rate)} reel iskonto)`}>
                    <span className="text-base font-semibold">
                      {t.seasons > 0 ? formatSim(t.value, 0) : "Kalan hak yok"}
                    </span>
                  </Row>
                  <Row label="İskonto oranına göre">
                    {t.values.map((x) => `${pct(x.rate)}: ${formatSim(x.value, 0)}`).join(" · ")}
                  </Row>
                  <Row label="Sayılan sezonlar">
                    {t.first_year != null
                      ? `${season(t.first_year)}'den itibaren ${t.seasons} sezon (ağaç ${v.max_age} yaşına kadar)`
                      : "—"}
                  </Row>
                </dl>
                <dl className="space-y-2 text-sm">
                  <Row label="İlan fiyatı">
                    {t.listing_price ? (
                      <span className="space-x-2">
                        <Sim wei={t.listing_price} />
                        <ValueToPrice value={t.value} price={t.listing_price} />
                      </span>
                    ) : (
                      "Satışta değil"
                    )}
                  </Row>
                  <Row label="Son satış fiyatı">
                    {t.last_trade_price ? (
                      <span className="space-x-2">
                        <Sim wei={t.last_trade_price} />
                        <ValueToPrice value={t.value} price={t.last_trade_price} />
                      </span>
                    ) : (
                      "Henüz satış yok"
                    )}
                  </Row>
                  <Row label="kg başına değer">
                    {simKg(b.value_per_kg)} beklenen · kötü %10 {simKg(b.tail_per_kg)}
                  </Row>
                </dl>
              </div>
              <Flows flows={v.flows ?? []} today={v.today} />
              <p className="text-xs text-stone-500">
                Değer, ağacın sahibine kalan ömrü boyunca düşecek beklenen net payın bugünkü değeridir. kg
                başına değer, bu ürünün {season(b.marketing_year)} sezonu için {b.scenarios} senaryodaki (hava
                yılı × fiyat yılı {years[0]}–{years[years.length - 1]}) riske kayıtsız hasat planından gelir
                ve {formatDay(b.as_of_day)} itibarıyla bilinen veriyle hesaplanmıştır; gelecek sezonlar aynı
                reel değerde varsayılır. Snapshot'ı alınmış sezonun ürünü önceki sahipte kalır, bu yüzden
                değere girmez. Sabit ücretli ve hibrit sözleşmede hizmet bedeli plan son gününden indirgenip
                düşülür; değer bu yüzden negatif olabilir. Hasat riski kuralları doğrulanmamıştır ve fiyat
                senaryoları gerçekleşen fiyatın ancak yaklaşık yarısını kapsar (M6.3).
              </p>
            </div>
          );
        }}
      </QueryView>
    </Card>
  );
}
