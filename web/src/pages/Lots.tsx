import { Link, useParams } from "react-router";
import { useConnection } from "wagmi";

import { BuyListing, ListForSale, SellToHal } from "../components/actions";
import { HistoryCard } from "../components/history";
import {
  Address,
  Card,
  Empty,
  Kg,
  QueryView,
  Row,
  StatusBadge,
  treeLabel,
  TableScroll,
} from "../components/ui";
import type { S } from "../lib/api";
import { ALIVE, useListings, useLot, useLots, useSpotBook } from "../lib/queries";
import { useSimCalendar } from "../lib/time";
import { formatKg, formatSimPerKg } from "../lib/units";
import { useCropName } from "./Seasons";

const GRADES: Record<number, string> = { 1: "A", 2: "B", 3: "C" };
const STORAGE: Record<number, string> = { 1: "Soğuk depo", 2: "Ortam sıcaklığı" };

export function lotTitle(lot: Pick<S["LotOut"], "lot_id" | "grade" | "harvest_week">, cropName: string) {
  return `Parti #${lot.lot_id} · ${cropName} · ${GRADES[lot.grade] ?? lot.grade} kalite · hafta ${lot.harvest_week}`;
}

export function Lots() {
  const lots = useLots();
  const cropName = useCropName();
  const { formatDay } = useSimCalendar();
  return (
    <>
      <h1>Ürün partileri</h1>
      <p className="text-sm text-stone-600">
        Aynı ürün, kalite, bölge, hasat haftası ve depolama koşulundaki hasatlar tek bir standart partide
        birleşir. 1 token = 1 gram.
      </p>
      <Card>
        <QueryView query={lots}>
          {(rows) =>
            rows.length === 0 ? (
              <Empty>Henüz onaylanmış hasat yok.</Empty>
            ) : (
              <TableScroll>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Parti</th>
                      <th>Durum</th>
                      <th>Dolaşımda</th>
                      <th>Onaylı / talep edilen</th>
                      <th>Son geçerlilik</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((l) => (
                      <tr key={l.lot_id}>
                        <td>
                          <Link className="font-medium text-brand-700" to={`/lots/${l.lot_id}`}>
                            {lotTitle(l, cropName(l.crop_id))}
                          </Link>
                        </td>
                        <td>
                          <StatusBadge status={l.status} />
                        </td>
                        <td>
                          <Kg grams={l.total_supply} />
                        </td>
                        <td>
                          <Kg grams={l.approved_grams} /> / <Kg grams={l.claimed_grams} />
                        </td>
                        <td>{formatDay(l.expiry_day)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableScroll>
            )
          }
        </QueryView>
      </Card>
    </>
  );
}

export function LotDetail() {
  const lotId = Number(useParams().id);
  const lot = useLot(lotId);
  const listings = useListings({ status: ALIVE, asset_type: "Harvest", token: lotId });
  const { address } = useConnection();
  const cropName = useCropName();
  const { formatDay } = useSimCalendar();

  return (
    <QueryView query={lot}>
      {(l) => {
        const mine = l.holders.find((h) => address && h.account === address.toLowerCase());
        const lotListings = listings.data ?? [];
        return (
          <>
            <div className="flex flex-wrap items-center gap-3">
              <h1>{lotTitle(l, cropName(l.crop_id))}</h1>
              <StatusBadge status={l.status} />
            </div>
            <div className="grid gap-6 lg:grid-cols-3">
              <Card title="Standart">
                <dl className="space-y-2 text-sm">
                  <Row label="Ürün">{cropName(l.crop_id)}</Row>
                  <Row label="Kalite">{GRADES[l.grade] ?? l.grade}</Row>
                  <Row label="Bölge">#{l.location_id}</Row>
                  <Row label="Hasat haftası">{l.harvest_week}</Row>
                  <Row label="Depolama">{STORAGE[l.storage_class] ?? l.storage_class}</Row>
                  <Row label="Son geçerlilik">{formatDay(l.expiry_day)}</Row>
                  <Row label="Dolaşımda">
                    <Kg grams={l.total_supply} />
                  </Row>
                  <Row label="Onaylı hasat">
                    <Kg grams={l.approved_grams} />
                  </Row>
                  <Row label="Talep edilen">
                    <Kg grams={l.claimed_grams} />
                  </Row>
                </dl>
              </Card>

              <Card title="Köken">
                {l.provenance.length === 0 ? (
                  <Empty>Kayıt yok.</Empty>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {l.provenance.map((p) => (
                      <li key={p.report_id} className="flex justify-between gap-2">
                        <span>
                          <Link className="text-brand-700" to={`/trees/${p.tree_id}`}>
                            {treeLabel(p.tree_id)}
                          </Link>{" "}
                          <span className="text-stone-400">· rapor #{p.report_id}</span>
                        </span>
                        <Kg grams={p.grams} />
                      </li>
                    ))}
                  </ul>
                )}
              </Card>

              <Card title="Sahipler">
                {l.holders.length === 0 ? (
                  <Empty>Henüz kimse talep etmedi.</Empty>
                ) : (
                  <ul className="space-y-2 text-sm">
                    {l.holders.map((h) => (
                      <li key={h.account} className="flex justify-between gap-2">
                        <Address value={h.account} you={address} />
                        <Kg grams={h.balance} />
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>

            <div className="grid gap-6 lg:grid-cols-2">
              {mine && l.status === "Active" && (
                <Card title="Satışa çıkar">
                  <ListForSale assetType="Harvest" tokenId={l.lot_id} maxGrams={mine.balance} />
                </Card>
              )}
              {mine && l.status === "Active" && (
                <Card title="Hal'e sat">
                  <SellToHal lotId={l.lot_id} maxGrams={mine.balance} />
                </Card>
              )}
              {l.status === "Active" && (
                <Card
                  title="Borsa"
                  actions={
                    <Link className="text-sm text-brand-700" to={`/borsa?lot=${l.lot_id}`}>
                      Borsada aç
                    </Link>
                  }
                >
                  <ExchangeSummary lotId={l.lot_id} />
                </Card>
              )}
              <Card title="İlanlar">
                {lotListings.length === 0 ? (
                  <Empty>Bu parti için aktif ilan yok.</Empty>
                ) : (
                  <div className="space-y-4">
                    {lotListings.map((x) => (
                      <div key={x.listing_id} className="rounded-lg border border-stone-200 p-3">
                        <div className="mb-2 text-sm">
                          <Address value={x.seller} you={address} /> · <Kg grams={x.remaining} /> ·{" "}
                          {formatSimPerKg(x.price_per_unit)}
                        </div>
                        <BuyListing listing={x} />
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>

            <HistoryCard kind="lot" id={l.lot_id} />
          </>
        );
      }}
    </QueryView>
  );
}

/** Best prices of the lot's exchange book (M7.5); the full book is on /borsa. */
function ExchangeSummary({ lotId }: { lotId: number }) {
  const book = useSpotBook(lotId).data;
  if (!book) return <Empty>Bu partinin borsa defteri henüz açılmadı.</Empty>;
  const bid = book.bids[0];
  const ask = book.asks[0];
  return (
    <dl className="space-y-2 text-sm">
      <Row label="En iyi alış">
        {bid ? `${formatSimPerKg(bid.price_per_gram)} · ${formatKg(bid.grams)}` : "—"}
      </Row>
      <Row label="En iyi satış">
        {ask ? `${formatSimPerKg(ask.price_per_gram)} · ${formatKg(ask.grams)}` : "—"}
      </Row>
    </dl>
  );
}
