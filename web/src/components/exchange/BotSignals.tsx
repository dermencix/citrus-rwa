/**
 * "What the bots see" (M8.6, ADR-0012): the exchange's trader presets' view of this lot before their
 * noise, and the market maker's quoting centre, computed by the API with the bots' own rules
 * (`heterogeneous.expectation`) from the indexed state. Inside the simulation; preset parameters.
 */
import { HonestyBadge } from "../HonestyBadge";
import { Badge, Empty, QueryView, TableScroll } from "../ui";
import type { S } from "../../lib/api";
import { formatBps } from "../../lib/metrics";
import { useBotSignals } from "../../lib/queries";
import { formatSimPerKg } from "../../lib/units";

const STRATEGY: Record<S["BotSignalOut"]["strategy"], { label: string; hint: string }> = {
  fundamentalist: { label: "Temelci", hint: "Referans fiyata (F) döner: F > p ise alır" },
  chartist: { label: "Momentumcu", hint: "Son 4 günün eğilimini 5 gün ileri taşır" },
  informed: { label: "Bilgili", hint: "Temelci; F, referansa uygulanan M6.1 tahmini (yoksa referans)" },
};

const DIRECTION: Record<S["BotSignalOut"]["direction"], [string, "green" | "red" | "neutral"]> = {
  buy: ["alış yönü", "green"],
  sell: ["satış yönü", "red"],
  none: ["eşiğin altında", "neutral"],
};

const ANCHOR_SOURCE = { hal: "Hal referansı", feed: "feed fiyatı (Hal'de ürün yok)" } as const;
const MID_SOURCE = {
  book: "defterin ortası",
  trade: "son işlem",
  anchor: "referans (defter ve işlem yok)",
} as const;
const REASON = {
  no_anchor: "Botların referans fiyatı yok (Hal'de ürün yok, feed bayat): bu partide emir vermezler.",
  lot_closed: "Partinin son günü geçti: botlar bu partide emir vermez.",
} as const;

function Signals({ s }: { s: S["BotSignalsOut"] }) {
  return (
    <div className="space-y-3">
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-stone-600">Referans</dt>
        <dd className="tabular-nums">
          {s.anchor ? formatSimPerKg(s.anchor) : "—"}
          {s.anchor_source && (
            <span className="ml-1 text-xs text-stone-500">{ANCHOR_SOURCE[s.anchor_source]}</span>
          )}
        </dd>
        <dt className="text-stone-600">Karşılaştırılan fiyat (p)</dt>
        <dd className="tabular-nums">
          {s.mid ? formatSimPerKg(s.mid) : "—"}
          {s.mid_source && <span className="ml-1 text-xs text-stone-500">{MID_SOURCE[s.mid_source]}</span>}
        </dd>
        <dt className="text-stone-600">Gördükleri</dt>
        <dd className="text-xs text-stone-600">
          {s.trades_seen} uzlaşmış işlem · son {s.trend_window_days} günde {s.history_days} referans raporu
          {s.forecast_bps != null ? ` · tahmin ${formatBps(s.forecast_bps)}` : " · tahmin yok"}
        </dd>
      </dl>
      {!s.available ? (
        <Empty>{s.reason ? REASON[s.reason] : "Bu parti için görüş yok."}</Empty>
      ) : (
        <>
          {!s.book_open && (
            <p className="text-xs text-amber-700">
              {s.engine_up ? "Defter açık değil" : "Motor yanıt vermiyor"}: botlar bu partide emir vermez.
            </p>
          )}
          <TableScroll>
            <table className="table text-sm" aria-label="Botların beklentisi" data-testid="bot-signals">
              <thead>
                <tr>
                  <th>Strateji</th>
                  <th className="text-right" title="w_f·(F − p)/p, ağırlıklarla">
                    Değer
                  </th>
                  <th className="text-right" title="Eğilim × ufuk, ağırlıklarla">
                    Eğilim
                  </th>
                  <th className="text-right">Beklenen değişim</th>
                  <th className="text-right">Eşik</th>
                  <th>Yön</th>
                </tr>
              </thead>
              <tbody>
                {s.strategies.map((r) => {
                  const [dir, tone] = DIRECTION[r.direction];
                  return (
                    <tr key={r.strategy} data-strategy={r.strategy}>
                      <td title={STRATEGY[r.strategy].hint}>{STRATEGY[r.strategy].label}</td>
                      <td className="text-right whitespace-nowrap tabular-nums">
                        {formatBps(r.fundamental_bps)}
                      </td>
                      <td className="text-right whitespace-nowrap tabular-nums">
                        {formatBps(r.chartist_bps)}
                      </td>
                      <td className="text-right font-medium whitespace-nowrap tabular-nums">
                        {formatBps(r.signal_bps)}
                      </td>
                      <td className="text-right whitespace-nowrap tabular-nums text-stone-500">
                        ±{formatBps(r.min_edge_bps)}
                      </td>
                      <td className="whitespace-nowrap">
                        <Badge tone={tone}>{dir}</Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </TableScroll>
          {s.market_maker && (
            <p className="text-xs text-stone-600" data-testid="mm-view">
              Piyasa yapıcı merkezi {formatSimPerKg(s.market_maker.anchor)}; alış ve satış ilk seviyesi bunun
              ±{formatBps(s.market_maker.half_spread_bps)} uzağında, {s.market_maker.levels} seviye, adım{" "}
              {formatBps(s.market_maker.level_step_bps)}. Envantere göre kayma ve Hal tabanı gösterilmez.
            </p>
          )}
        </>
      )}
      <p className="text-xs text-stone-500">
        Botların kendi kurallarıyla, bugünkü indexlenmiş durumdan. Gürültü (ε), fiyat payı, emir büyüklüğü ve
        parti seçimi bot ve tur başına rastgeledir, gösterilmez; yön bu yüzden kesin değildir. Senaryonun
        botları ön ayarlardan farklı parametrelerle çalışabilir.
      </p>
    </div>
  );
}

export function BotSignals({ lotId, live }: { lotId: number; live: boolean }) {
  const signals = useBotSignals(lotId, live);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1">
        <HonestyBadge kind="simulation" />
        <Badge>Varsayılan ön ayarlar</Badge>
      </div>
      <QueryView query={signals}>{(s) => <Signals s={s} />}</QueryView>
    </div>
  );
}
