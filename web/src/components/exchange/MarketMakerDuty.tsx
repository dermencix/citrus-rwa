/**
 * The market maker's presence on this lot today (M8.6): how much of the day it quoted both sides
 * within the spread limit with at least 10 kg each (RTS 8 style). Only measured: nothing in the
 * simulation depends on it (§19). Shown only when the scenario has a market maker.
 */
import { HonestyBadge } from "../HonestyBadge";
import { formatShare, lotQuality, OBLIGATION } from "../../lib/metrics";
import { useExchangeMetrics } from "../../lib/queries";

export function MarketMakerDuty({ lotId }: { lotId: number }) {
  const metrics = useExchangeMetrics(1).data;
  const q = lotQuality(metrics, lotId);
  if (!metrics?.participant || !q || q.observed === 0) return null;
  const met = q.participant_obligation !== null && q.participant_obligation >= OBLIGATION.share;
  return (
    <div
      className="flex flex-wrap items-center gap-1.5 text-xs text-stone-600"
      data-testid="mm-duty"
      title={`Bugün piyasa yapıcının spread sınırı içinde, her iki tarafta en az ${OBLIGATION.minKg} kg ile kotasyon verdiği zamanın payı; yükümlülük ölçüsü zamanın %${OBLIGATION.share * 100}'si`}
    >
      <span>
        Piyasa yapıcı bugün: iki taraflı {formatShare(q.participant_presence)} · ≥{OBLIGATION.minKg} kg ile{" "}
        <span className={met ? "text-leaf-700" : "text-amber-700"}>
          {formatShare(q.participant_obligation)}
        </span>{" "}
        (ölçüt ≥%{OBLIGATION.share * 100})
      </span>
      <HonestyBadge kind="measured" />
    </div>
  );
}
