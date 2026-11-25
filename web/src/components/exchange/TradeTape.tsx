/**
 * The trading terminal's tape (M8.4, ADR-0012): the lot's matches in engine order, newest first,
 * from the moment the engine made them; a match not settled on chain yet says "bekliyor". Who
 * bought and sold comes with the scenario's labels (accounts, bots); your own trades stand out.
 */
import { useConnection } from "wagmi";

import type { S } from "../../lib/api";
import { HONESTY, isBot } from "../../lib/honesty";
import { useSpotTrades } from "../../lib/queries";
import { useSimCalendar } from "../../lib/time";
import { formatKg, formatSimPerKg } from "../../lib/units";
import { Address, Badge, Empty, TableScroll } from "../ui";

const ROWS = 30;

function Who({
  address,
  label,
  kind,
  you,
}: {
  address: string;
  label: string | null;
  kind: string | null;
  you?: string;
}) {
  const bot = isBot(kind) && (
    <span className="badge ml-1 bg-sky-100 text-sky-700" title={HONESTY.bot.label} data-bot={kind}>
      bot
    </span>
  );
  if (label) {
    const isYou = you !== undefined && you.toLowerCase() === address.toLowerCase();
    return (
      <span className="text-xs" title={address}>
        {label}
        {bot}
        {isYou && <span className="badge ml-1 bg-brand-100 text-brand-700">siz</span>}
      </span>
    );
  }
  return (
    <>
      <Address value={address} you={you} />
      {bot}
    </>
  );
}

export function TradeTape({ lotId, live }: { lotId: number; live: boolean }) {
  const { address } = useConnection();
  const trades = useSpotTrades({ lot: lotId }, live);
  const { shortDay } = useSimCalendar();
  const rows: S["SpotTradeOut"][] = [...(trades.data ?? [])].reverse().slice(0, ROWS);
  if (rows.length === 0) return <Empty>Bu partide henüz işlem yok.</Empty>;
  const me = address?.toLowerCase();
  return (
    <TableScroll>
      <table className="w-full text-sm" aria-label="İşlem bandı" data-testid="trade-tape">
        <thead>
          <tr className="text-left text-xs text-stone-500">
            <th>Gün</th>
            <th>Fiyat</th>
            <th>Miktar</th>
            <th>Alıcı</th>
            <th>Satıcı</th>
            <th>Durum</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((t) => {
            const mine = me !== undefined && (t.buyer === me || t.seller === me);
            return (
              <tr
                key={t.fill_id}
                data-trade-status={t.status}
                className={`border-t border-stone-100 align-top ${mine ? "bg-brand-50" : ""}`}
              >
                <td className="py-1.5 text-xs text-stone-500">{shortDay(t.day)}</td>
                {/* Green when the taker bought (it lifted an ask), red when it sold into a bid. */}
                <td className={`tabular-nums ${t.taker_side === 0 ? "text-leaf-700" : "text-red-700"}`}>
                  {formatSimPerKg(t.price_per_gram)}
                </td>
                <td className="tabular-nums">{formatKg(t.amount)}</td>
                <td>
                  <Who address={t.buyer} label={t.buyer_label} kind={t.buyer_kind} you={address} />
                </td>
                <td>
                  <Who address={t.seller} label={t.seller_label} kind={t.seller_kind} you={address} />
                </td>
                <td>
                  {t.status === "pending" ? (
                    <Badge tone="amber">bekliyor</Badge>
                  ) : (
                    <Badge tone="green">uzlaştı</Badge>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-1 text-xs text-stone-500">
        Eşleşme anından; zincirde bozulan dolumlar listede yok. Yeşil: gelen emir aldı; kırmızı: sattı.
        {rows.some((t) => isBot(t.buyer_kind) || isBot(t.seller_kind)) &&
          " bot: simülasyon botu; kararları simülasyon içinde."}
      </p>
    </TableScroll>
  );
}
