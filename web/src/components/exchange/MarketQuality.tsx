/** Market quality of a lot's product (M7.6.3): how two-sided, tight, deep and fast the market is. */
import { type ReactNode, useState } from "react";

import { HonestyBadge } from "../HonestyBadge";
import { Empty, QueryView } from "../ui";
import {
  formatBps,
  formatDuration,
  formatKgFloat,
  formatShare,
  hasBook,
  MISSING,
  productQuality,
} from "../../lib/metrics";
import { useExchangeMetrics } from "../../lib/queries";

const WINDOWS = [
  { days: 1, label: "Bugün" },
  { days: 7, label: "7 gün" },
] as const;

function Row({ label, value, hint }: { label: ReactNode; value: string; hint?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-stone-100 py-1.5 last:border-0">
      <dt className="text-stone-600" title={hint}>
        {label}
      </dt>
      <dd className="tabular-nums">{value}</dd>
    </div>
  );
}

export function MarketQuality({ cropId, grade }: { cropId: number; grade: number }) {
  const [days, setDays] = useState<number>(7);
  const metrics = useExchangeMetrics(days);
  return (
    <div data-testid="market-quality">
      <div className="mb-2 flex gap-2" role="tablist" aria-label="Pencere">
        {WINDOWS.map((w) => (
          <button
            key={w.days}
            type="button"
            role="tab"
            aria-selected={days === w.days}
            className={`btn py-0.5 text-xs ${days === w.days ? "btn-primary" : "btn-secondary"}`}
            onClick={() => setDays(w.days)}
          >
            {w.label}
          </button>
        ))}
      </div>
      <QueryView query={metrics}>
        {(m) => {
          const q = productQuality(m, cropId, grade);
          if (!hasBook(q)) return <Empty>Yetersiz veri: bu pencerede defter gözlenmedi.</Empty>;
          const depth = q.depth_band_kg["200"] ?? {};
          const cost = q.cost_bps["50"] ?? {};
          const latency = q.latency.match_to_settled ?? {};
          return (
            <>
              <dl className="text-sm">
                <Row
                  label="İki taraflı defter"
                  value={formatShare(q.two_sided_share)}
                  hint="Hem alış hem satış emri olan zamanın payı"
                />
                <Row
                  label="Spread (medyan)"
                  value={formatBps(q.spread_bps.median)}
                  hint="(satış − alış) / orta"
                />
                <Row
                  label="Derinlik ±%2 (alış / satış)"
                  value={`${formatKgFloat(depth.bid)} / ${formatKgFloat(depth.ask)}`}
                />
                <Row
                  label="50 kg al-sat maliyeti"
                  value={
                    cost.round_trip === null || cost.round_trip === undefined
                      ? `${MISSING} (doldurulabilir ${formatShare(cost.fillable_share)})`
                      : `${formatBps(cost.round_trip)} (doldurulabilir ${formatShare(cost.fillable_share)})`
                  }
                  hint="50 kg alıp hemen satmanın defteri yürüyerek ortaya göre maliyeti"
                />
                <Row
                  label="Etkin spread"
                  value={formatBps(q.effective_spread_bps)}
                  hint="İşlemlerin, emir geldiği anki ortaya göre maliyetinin iki katı"
                />
                <Row
                  label="Uzlaşma (p50 / p95)"
                  value={`${formatDuration(latency.p50, m.unit)} / ${formatDuration(latency.p95, m.unit)}`}
                  hint="Eşleşmeden zincirde uzlaşmaya"
                />
                <Row label="İşlem · hacim" value={`${q.trades} · ${formatKgFloat(q.volume_kg)}`} />
                {m.participant && (
                  <Row
                    label={
                      <>
                        Piyasa yapıcı varlığı · uyumu <HonestyBadge kind="measured" />
                      </>
                    }
                    value={`${formatShare(q.participant_presence)} · ${formatShare(q.participant_obligation)}`}
                    hint="Spread'i %5'i aşmayan iki taraflı kotasyon verdiği zamanın payı; uyum: her iki tarafta da en az 10 kg ile (RTS 8 tarzı, yalnızca ölçülür)"
                  />
                )}
              </dl>
              <p className="mt-2 text-xs text-stone-500">
                Ürünün bütün partileri birlikte; son {days === 1 ? "gün" : `${days} gün`}.
              </p>
              {m.unit === "event" && (
                <p className="mt-2 text-xs text-stone-500">
                  Pencerede saat damgası olmayan eski kayıtlar var: süreler olay sayısıyla ölçülüyor.
                </p>
              )}
            </>
          );
        }}
      </QueryView>
    </div>
  );
}
