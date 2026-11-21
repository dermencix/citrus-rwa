import { useConnection } from "wagmi";

import type { S } from "../../lib/api";
import { errorMessage } from "../../lib/errors";
import { useSpotFills } from "../../lib/queries";
import { BUY } from "../../lib/spotOrder";
import { formatKg, formatSimPerKg, shortHash } from "../../lib/units";
import { Address, Badge, Empty, type Tone, TableScroll } from "../ui";

const STATUS: Record<S["SpotFillOut"]["status"], [string, Tone]> = {
  matched: ["Eşleşti", "blue"],
  sending: ["Gönderiliyor", "amber"],
  settled: ["Uzlaştı", "green"],
  busted: ["Bozuldu", "red"],
};

const CULPRIT: Record<string, string> = {
  maker: "bekleyen emir",
  taker: "gelen emir",
  none: "emir suçlu değil",
};

/** Fills and where their settlement stands: matched in the engine, sent, settled or busted. */
export function SpotFills({ lotId, mine }: { lotId?: number; mine?: boolean }) {
  const { address } = useConnection();
  const filter = mine ? { trader: address?.toLowerCase() } : { lot: lotId };
  const fills = useSpotFills(filter);
  if (mine && !address) return <Empty>Dolumlarınızı görmek için bir hesap seçin.</Empty>;
  const rows = [...(fills.data ?? [])].reverse().slice(0, 50);
  if (rows.length === 0) return <Empty>Henüz dolum yok.</Empty>;
  return (
    <TableScroll>
      <table className="w-full text-sm" aria-label={mine ? "Dolumlarım" : "Son işlemler"}>
        <thead>
          <tr className="text-left text-xs text-stone-500">
            <th>#</th>
            <th>Parti</th>
            <th>Fiyat</th>
            <th>Miktar</th>
            <th>Alıcı</th>
            <th>Satıcı</th>
            <th>Durum</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((f) => {
            const [label, tone] = STATUS[f.status];
            return (
              <tr key={f.fill_id} data-fill-status={f.status} className="border-t border-stone-100 align-top">
                <td className="py-2 text-stone-400">{f.fill_id}</td>
                <td>#{f.lot_id}</td>
                <td className={`tabular-nums ${f.maker_side === BUY ? "text-red-700" : "text-leaf-700"}`}>
                  {formatSimPerKg(f.price_per_gram)}
                </td>
                <td className="tabular-nums">{formatKg(f.amount)}</td>
                <td>
                  <Address value={f.buyer} you={address} />
                </td>
                <td>
                  <Address value={f.seller} you={address} />
                </td>
                <td>
                  <Badge tone={tone}>{label}</Badge>
                  {f.status === "busted" && (
                    <div className="text-xs text-stone-500">
                      {(f.error_name && (errorMessage(f.error_name) ?? f.error_name)) || "nedeni bilinmiyor"}
                      {f.culprit && ` · ${CULPRIT[f.culprit] ?? f.culprit}`}
                    </div>
                  )}
                  {f.tx_hash && (
                    <div className="font-mono text-xs text-stone-400">{shortHash(f.tx_hash)}</div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}
