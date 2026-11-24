/**
 * The trader's positions (M8.5, ADR-0012): per lot what is held at average cost (a claim costs what
 * the Hal would have paid that day), what sales realized, and what the holding is worth today two
 * ways: the Hal's price (always there, the cautious one) and the book's bids (if anyone bids).
 */
import { Link } from "react-router";
import { useConnection } from "wagmi";

import type { S } from "../../lib/api";
import { usePositions } from "../../lib/queries";
import { formatKg, formatSim, formatSimPerKg } from "../../lib/units";
import { Badge, Empty, TableScroll } from "../ui";

function Money({ wei, signed = false }: { wei: string | null | undefined; signed?: boolean }) {
  if (wei == null) return <span className="text-stone-400">—</span>;
  const v = BigInt(wei);
  const tone = !signed || v === 0n ? "" : v > 0n ? "text-leaf-700" : "text-red-700";
  return <span className={`tabular-nums ${tone}`}>{`${signed && v > 0n ? "+" : ""}${formatSim(v, 2)}`}</span>;
}

function Row({ p }: { p: S["PositionOut"] }) {
  return (
    <tr className="border-t border-stone-100 align-top" data-position-lot={p.lot_id}>
      <td className="py-1.5">
        <Link className="text-brand-700 underline" to={`/lots/${p.lot_id}`}>
          #{p.lot_id}
        </Link>
        {p.lot_status !== "Active" && <div className="text-xs text-stone-400">{p.lot_status}</div>}
      </td>
      <td className="tabular-nums">{formatKg(p.held)}</td>
      <td>
        <Money wei={p.cost} />
        <div className="text-xs text-stone-500">
          {p.avg_cost_per_gram
            ? `ort. ${formatSimPerKg(p.avg_cost_per_gram)}`
            : !p.cost_known
              ? "maliyet bilinmiyor"
              : ""}
        </div>
      </td>
      <td>
        <Money wei={p.hal_value} />
        <div className="text-xs">
          <Money wei={p.unrealized_hal} signed />
        </div>
      </td>
      <td>
        <Money wei={p.bid_value} />
        {p.bid_grams != null && p.bid_grams < p.held && (
          <div className="text-xs text-stone-500">yalnız {formatKg(p.bid_grams)}</div>
        )}
        <div className="text-xs">
          <Money wei={p.unrealized_bid} signed />
        </div>
      </td>
      <td>
        <Money wei={p.realized} signed />
      </td>
    </tr>
  );
}

export function Positions({ live }: { live: boolean }) {
  const { address } = useConnection();
  const positions = usePositions(address?.toLowerCase(), live);
  if (!address) return <Empty>Portföyünüzü görmek için bir hesap seçin.</Empty>;
  if (!positions.data) return <Empty>Yükleniyor…</Empty>;
  const { totals, pending } = positions.data;
  const open = positions.data.positions.filter((p) => p.held > 0);
  const closed = positions.data.positions.filter((p) => p.held === 0);
  if (open.length === 0 && closed.length === 0) return <Empty>Henüz ürününüz ya da işleminiz yok.</Empty>;
  return (
    <div className="space-y-3" data-testid="positions">
      <TableScroll>
        <table className="w-full text-sm" aria-label="Portföyüm">
          <thead>
            <tr className="text-left text-xs text-stone-500">
              <th>Parti</th>
              <th>Elde</th>
              <th>Maliyet</th>
              <th>Hal değeri · K/Z</th>
              <th>Defterde · K/Z</th>
              <th>Gerçekleşen</th>
            </tr>
          </thead>
          <tbody>
            {open.map((p) => (
              <Row key={p.lot_id} p={p} />
            ))}
            {closed.length > 0 && (
              <tr>
                <td colSpan={6} className="pt-3 text-xs text-stone-500">
                  Kapanmış pozisyonlar ({closed.length})
                </td>
              </tr>
            )}
            {closed.map((p) => (
              <Row key={p.lot_id} p={p} />
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-stone-200 font-medium" data-testid="positions-totals">
              <td>Toplam</td>
              <td />
              <td>
                <Money wei={totals.cost} />
              </td>
              <td>
                <Money wei={totals.hal_value} />
                <div className="text-xs">
                  <Money wei={totals.unrealized_hal} signed />
                </div>
              </td>
              <td />
              <td>
                <Money wei={totals.realized} signed />
              </td>
            </tr>
          </tfoot>
        </table>
      </TableScroll>
      {pending.length > 0 && (
        <p className="text-xs text-stone-600">
          <Badge tone="amber">bekliyor</Badge>{" "}
          {pending
            .map(
              (f) =>
                `#${f.lot_id} ${f.side === "buy" ? "alış" : "satış"} ${formatKg(f.amount)} · ${formatSimPerKg(f.price_per_gram)}`,
            )
            .join(", ")}{" "}
          — eşleşti, zincirde henüz uzlaşmadı; miktara ve maliyete uzlaşınca girer.
        </p>
      )}
      <p className="text-xs text-stone-500">
        Ortalama maliyet. Claim edilen ürünün maliyeti, o gün Hal'e satılsaydı ödenecek tutardır (o günün
        referansıyla); satın alınanın maliyeti ödenen tutardır (komisyon dahil). Hal değeri bugünkü referansla
        hesaplanır ve her zaman gerçekleşebilir; defterdeki değer en iyi alışlarla, kendi alış emirleriniz
        dahil. K/Z maliyete göre; gerçekleşen, satışların geliri eksi maliyetidir.
      </p>
    </div>
  );
}
