/** Spot exchange (M7.5, ADR-0009) and its trading terminal (M8, ADR-0012): one limit order book per
 *  lot, signed orders, settlement on chain; chart, depth, tape and order entry on one screen. */
import { lazy, Suspense, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { OrderBook, FeedBadge } from "../components/exchange/OrderBook";
import { OrderForm } from "../components/exchange/OrderForm";
import { Positions } from "../components/exchange/Positions";
import { BotSignals } from "../components/exchange/BotSignals";
import { MarketMakerDuty } from "../components/exchange/MarketMakerDuty";
import { MarketQuality } from "../components/exchange/MarketQuality";
import { MyOrders } from "../components/exchange/MyOrders";
import { SpotFills } from "../components/exchange/SpotFills";
import { TradeTape } from "../components/exchange/TradeTape";
import { LotRiskStrip } from "../components/RiskCalendar";
import { Card, Empty, QueryView } from "../components/ui";
import type { S } from "../lib/api";
import { useEngineFeed } from "../lib/engineFeed";
import { useLots, useSpotBook } from "../lib/queries";
import { formatSimPerKg } from "../lib/units";
import { lotTitle } from "./Lots";

// M8.2: the chart library loads with the chart, not with the app.
const PriceChart = lazy(() => import("../components/exchange/PriceChart"));
import { useCropName } from "./Seasons";

function BestPrices({ lotId }: { lotId: number }) {
  const book = useSpotBook(lotId).data;
  if (!book) return <span className="text-xs text-stone-400">defter yok</span>;
  const bid = book.bids[0]?.price_per_gram;
  const ask = book.asks[0]?.price_per_gram;
  return (
    <span className="text-xs tabular-nums">
      <span className="text-leaf-700">{bid ? formatSimPerKg(bid) : "—"}</span>
      {" / "}
      <span className="text-red-700">{ask ? formatSimPerKg(ask) : "—"}</span>
    </span>
  );
}

function LotList({ lots, selected }: { lots: S["LotOut"][]; selected?: number }) {
  const cropName = useCropName();
  if (lots.length === 0) return <Empty>Aktif parti yok.</Empty>;
  return (
    <ul className="space-y-1" aria-label="Partiler">
      {lots.map((l) => (
        <li key={l.lot_id}>
          <Link
            to={`/borsa?lot=${l.lot_id}`}
            className={`block rounded-lg px-3 py-2 text-sm ${selected === l.lot_id ? "bg-brand-100" : "hover:bg-stone-100"}`}
          >
            <div className="font-medium">{lotTitle(l, cropName(l.crop_id))}</div>
            <BestPrices lotId={l.lot_id} />
          </Link>
        </li>
      ))}
    </ul>
  );
}

const PANELS = [
  { key: "chart", label: "Grafik" },
  { key: "book", label: "Defter" },
  { key: "tape", label: "İşlemler" },
  { key: "order", label: "Emir" },
  { key: "bots", label: "Botlar" },
] as const;

const TABS = [
  { key: "orders", label: "Açık emirlerim" },
  { key: "positions", label: "Portföyüm" },
  { key: "mine", label: "Dolumlarım" },
  { key: "lot", label: "Son işlemler" },
] as const;

export function Exchange() {
  const [params] = useSearchParams();
  const lots = useLots();
  const lotParam = params.get("lot");
  const lotId = lotParam !== null && /^\d+$/.test(lotParam) ? Number(lotParam) : undefined;
  const feed = useEngineFeed(lotId);
  const book = useSpotBook(lotId, feed === "live");
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("orders");
  const [panel, setPanel] = useState<(typeof PANELS)[number]["key"]>("chart");
  const shown = (key: (typeof PANELS)[number]["key"]) => (panel === key ? "" : "hidden md:block");
  const cropName = useCropName();
  const selected = lots.data?.find((l) => l.lot_id === lotId);
  const lotName = selected ? lotTitle(selected, cropName(selected.crop_id)) : `#${lotId}`;

  return (
    <>
      <h1>Borsa</h1>
      <p className="text-sm text-stone-600">
        Parti başına limit emir defteri. Emirler cüzdanınızla imzalanır; eşleşen emirleri operatör zincire
        gönderir ve ürün ile SIM aynı işlemde el değiştirir. Emir verirken varlıklarınız cüzdanınızda kalır.
      </p>
      <div className="grid gap-6 lg:grid-cols-[16rem_1fr]">
        <Card title="Partiler">
          <QueryView query={lots}>
            {(all) => <LotList lots={all.filter((l) => l.status === "Active")} selected={lotId} />}
          </QueryView>
        </Card>
        {lotId === undefined ? (
          <Card title="Parti seçin">
            <Empty>Soldan bir parti seçin.</Empty>
          </Card>
        ) : (
          <div className="space-y-4">
            {/* M8.4: on a narrow screen one panel at a time; from md on, all of them. */}
            <div className="flex gap-1 md:hidden" role="tablist" aria-label="Terminal">
              {PANELS.map((p) => (
                <button
                  key={p.key}
                  type="button"
                  role="tab"
                  aria-selected={panel === p.key}
                  className={`btn flex-1 py-1 text-xs ${panel === p.key ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setPanel(p.key)}
                >
                  {p.label}
                </button>
              ))}
            </div>
            <div className="grid gap-6 md:grid-cols-2">
              {selected && (
                <div className={`md:col-span-2 ${shown("chart")}`}>
                  <Card title={`Fiyat grafiği · ${lotName}`}>
                    <div className="space-y-4">
                      <Suspense fallback={<Empty>Grafik yükleniyor…</Empty>}>
                        <PriceChart lot={selected} live={feed === "live"} />
                      </Suspense>
                      {/* M8.6: weather risk under the chart, never on its price axis. */}
                      <LotRiskStrip expiryDay={selected.expiry_day} />
                    </div>
                  </Card>
                </div>
              )}
              <div className={shown("book")}>
                <Card title="Derinlik" actions={<FeedBadge state={feed} />}>
                  <div className="space-y-3">
                    <OrderBook book={book.data} />
                    <MarketMakerDuty lotId={lotId} />
                  </div>
                </Card>
              </div>
              <div className={`md:row-span-2 ${shown("order")}`}>
                <Card title={`Emir ver · ${lotName}`}>
                  <OrderForm lotId={lotId} book={book.data} />
                </Card>
              </div>
              <div className={shown("tape")}>
                <Card title="İşlem bandı">
                  <TradeTape lotId={lotId} live={feed === "live"} />
                </Card>
              </div>
              <div className={`md:col-span-2 ${shown("bots")}`}>
                <Card title="Botlar ne görüyor">
                  <BotSignals lotId={lotId} live={feed === "live"} />
                </Card>
              </div>
              {selected && (
                <div className={`md:col-span-2 ${shown("chart")}`}>
                  <Card title="Piyasa kalitesi">
                    <MarketQuality cropId={selected.crop_id} grade={selected.grade} />
                  </Card>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      <Card
        title={
          <div className="flex gap-2" role="tablist">
            {TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={tab === t.key}
                className={`btn py-1 text-sm ${tab === t.key ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setTab(t.key)}
              >
                {t.label}
              </button>
            ))}
          </div>
        }
      >
        {tab === "orders" && <MyOrders live={feed === "live"} />}
        {tab === "positions" && <Positions live={feed === "live"} />}
        {tab === "mine" && <SpotFills mine />}
        {tab === "lot" &&
          (lotId === undefined ? <Empty>Önce bir parti seçin.</Empty> : <SpotFills lotId={lotId} />)}
      </Card>

      <Card title="Güven modeli">
        <ul className="list-disc space-y-1 pl-5 text-sm text-stone-600">
          <li>
            Operatör (borsa) imzanız olmadan işlem yapamaz; emrinizin fiyat limitini ve miktarını aşamaz.
            İşlem fiyatı her zaman bekleyen emrin fiyatıdır.
          </li>
          <li>
            Operatör emirleri geciktirebilir, sırasını değiştirebilir, hiç işlemeyebilir; iki emrin hangisinin
            bekleyen (maker) sayılacağını seçerek fiyatı iki limitin arasında belirleyebilir.
          </li>
          <li>
            Kaçış yolu her zaman sizde: "Zincirde iptal" tek emri, "Bütün emirlerimi zincirde iptal et"
            hepsini operatöre gerek kalmadan geçersiz kılar. Pazar ilanlarınızın toplu iptali ayrı bir
            işlemdir.
          </li>
          <li>Yönetici komisyon oranını (en çok %10) değiştirebilir; komisyon emre imzalanmaz.</li>
        </ul>
      </Card>
    </>
  );
}
