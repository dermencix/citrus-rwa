import type { S } from "../../lib/api";
import type { FeedState } from "../../lib/engineFeed";
import { formatKg, formatSimPerKg } from "../../lib/units";
import { Badge, Empty } from "../ui";

const FEED_LABEL: Record<FeedState, string> = { live: "canlı", connecting: "bağlanıyor", polling: "yoklama" };

export function FeedBadge({ state }: { state: FeedState }) {
  return (
    <span data-feed={state} title="Motorun canlı akışı (WebSocket); yoksa 3 sn'de bir yenilenir">
      <Badge tone={state === "live" ? "green" : "neutral"}>{FEED_LABEL[state]}</Badge>
    </span>
  );
}

function Side({ title, levels, tone }: { title: string; levels: S["SpotLevelOut"][]; tone: string }) {
  return (
    <div>
      <div className="label">{title}</div>
      {levels.length === 0 ? (
        <p className="py-2 text-xs text-stone-400">Emir yok</p>
      ) : (
        <table className="w-full text-sm" aria-label={title}>
          <tbody>
            {levels.map((lv) => (
              <tr key={lv.price_per_gram} data-mm={lv.mm_grams > 0 ? lv.mm_grams : undefined}>
                <td className={`py-0.5 tabular-nums ${tone}`}>{formatSimPerKg(lv.price_per_gram)}</td>
                <td className="py-0.5 text-right tabular-nums">{formatKg(lv.grams)}</td>
                <td className="py-0.5 text-right text-xs text-stone-400">
                  {lv.mm_grams > 0 && (
                    <span
                      className="badge mr-1 bg-sky-100 text-sky-700"
                      title={`${formatKg(lv.mm_grams)} piyasa yapıcının (simülasyon botu)`}
                    >
                      PY {lv.mm_grams === lv.grams ? "" : formatKg(lv.mm_grams)}
                    </span>
                  )}
                  {lv.orders} emir
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

/** Depth of one lot's book: sells above (best last), buys below (best first), and the spread. */
export function OrderBook({ book }: { book: S["SpotBookOut"] | null | undefined }) {
  if (!book) return <Empty>Bu partinin defteri henüz yok (köprü partiyi motora kaydedince açılır).</Empty>;
  const bestAsk = book.asks[0]?.price_per_gram;
  const bestBid = book.bids[0]?.price_per_gram;
  const spread = bestAsk && bestBid ? BigInt(bestAsk) - BigInt(bestBid) : undefined;
  return (
    <div className="space-y-3">
      {!book.open && <p className="text-xs text-amber-700">Defter kapalı: partinin son günü geçti.</p>}
      <Side title="Satışlar" levels={[...book.asks].reverse()} tone="text-red-700" />
      <p className="text-center text-xs text-stone-500">
        {spread !== undefined ? `Fark: ${formatSimPerKg(spread)}` : "Karşılıklı emir yok"}
      </p>
      <Side title="Alışlar" levels={book.bids} tone="text-leaf-700" />
      {[...book.asks, ...book.bids].some((lv) => lv.mm_grams > 0) && (
        <p className="text-xs text-stone-500">
          <span className="badge mr-1 bg-sky-100 text-sky-700">PY</span>
          piyasa yapıcının emri (simülasyon botu); yanında yalnızca seviyenin bir kısmıysa miktarı.
        </p>
      )}
    </div>
  );
}
