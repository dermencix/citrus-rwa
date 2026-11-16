import { useState } from "react";
import { Link } from "react-router";
import { useConnection } from "wagmi";

import { BuyListing } from "../components/actions";
import { TxButton } from "../components/TxButton";
import { Address, Card, Empty, Kg, QueryView, Sim, treeLabel, TableScroll } from "../components/ui";
import { ValueToPrice } from "../components/valuation";
import type { S } from "../lib/api";
import { useContracts } from "../lib/config";
import { ALIVE, useListings, useTrades, useTreeValues } from "../lib/queries";
import { formatSim, formatSimPerKg, parseSim, simPerKgToWeiPerGram } from "../lib/units";
import { txStep } from "../lib/useTx";

function SellerControls({ listing }: { listing: S["ListingOut"] }) {
  const contracts = useContracts();
  const [price, setPrice] = useState("");
  const isTree = listing.asset_type === "Tree";
  let newPrice: bigint | undefined;
  try {
    newPrice = price ? (isTree ? parseSim(price) : simPerKgToWeiPerGram(price)) : undefined;
  } catch {
    newPrice = undefined;
  }
  const id = BigInt(listing.listing_id);
  return (
    <div className="flex flex-wrap items-start gap-2">
      <input
        className="input w-28"
        value={price}
        onChange={(e) => setPrice(e.target.value)}
        placeholder={isTree ? "SIM" : "SIM/kg"}
        aria-label="Yeni fiyat"
      />
      <TxButton
        variant="secondary"
        disabled={!newPrice || newPrice <= 0n}
        steps={() =>
          newPrice
            ? [txStep("Fiyat", { ...contracts.market, functionName: "updatePrice", args: [id, newPrice] })]
            : null
        }
      >
        Fiyatı güncelle
      </TxButton>
      <TxButton
        variant="secondary"
        steps={() => [txStep("İptal", { ...contracts.market, functionName: "cancel", args: [id] })]}
      >
        İlanı iptal et
      </TxButton>
    </div>
  );
}

function TreeValueNote({ value, price }: { value?: S["TreeValueOut"]; price: string }) {
  if (!value || value.seasons === 0) return null;
  return (
    <div className="mt-1 space-y-1 text-xs text-stone-500">
      <div>Tahmini değer {formatSim(value.value, 0)}</div>
      <ValueToPrice value={value.value} price={price} />
    </div>
  );
}

function ListingTable({ rows, kind }: { rows: S["ListingOut"][]; kind: "Tree" | "Harvest" }) {
  const { address } = useConnection();
  const values = useTreeValues();
  const valueOf = new Map((values.data?.trees ?? []).map((v) => [v.tree_id, v]));
  if (rows.length === 0) return <Empty>Aktif ilan yok.</Empty>;
  return (
    <TableScroll>
      <table className="table">
        <thead>
          <tr>
            <th>{kind === "Tree" ? "Ağaç" : "Parti"}</th>
            <th>Satıcı</th>
            <th>{kind === "Tree" ? "Fiyat" : "Kalan · Fiyat"}</th>
            <th className="w-80">İşlem</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((l) => {
            const own = address?.toLowerCase() === l.seller;
            return (
              <tr key={l.listing_id}>
                <td>
                  <Link
                    className="font-medium text-brand-700"
                    to={kind === "Tree" ? `/trees/${l.token_id}` : `/lots/${l.token_id}`}
                  >
                    {kind === "Tree" ? treeLabel(l.token_id) : `Parti #${l.token_id}`}
                  </Link>
                  <div className="text-xs text-stone-400">İlan #{l.listing_id}</div>
                  {l.status === "stale" && (
                    <div className="text-xs text-amber-700" title="Satıcıda varlık ya da pazar onayı yok">
                      Şu an alınamaz
                    </div>
                  )}
                </td>
                <td>
                  <Address value={l.seller} you={address} />
                </td>
                <td>
                  {kind === "Tree" ? (
                    <>
                      <Sim wei={l.price_per_unit} />
                      <TreeValueNote value={valueOf.get(l.token_id)} price={l.price_per_unit} />
                    </>
                  ) : (
                    <>
                      <Kg grams={l.remaining} /> · {formatSimPerKg(l.price_per_unit)}
                      {l.fillable_amount < l.remaining && (
                        <div className="text-xs text-amber-700">
                          Şu an alınabilir: <Kg grams={l.fillable_amount} />
                        </div>
                      )}
                    </>
                  )}
                </td>
                <td>{own ? <SellerControls listing={l} /> : <BuyListing listing={l} />}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}

export function Market() {
  const [buyableOnly, setBuyableOnly] = useState(false);
  const listings = useListings({ status: buyableOnly ? ["buyable"] : ALIVE });
  const trades = useTrades();
  const { address } = useConnection();
  return (
    <>
      <h1>Pazar</h1>
      <p className="text-sm text-stone-600">
        Sabit fiyatlı, emanetsiz ilanlar: varlık satışa kadar satıcının cüzdanında kalır, ödeme ve teslim aynı
        işlemde olur. Ürünlerde kısmi alım yapılabilir.
      </p>
      <label className="flex items-center gap-2 text-sm text-stone-700">
        <input type="checkbox" checked={buyableOnly} onChange={(e) => setBuyableOnly(e.target.checked)} />
        Yalnızca şu an alınabilir ilanlar
      </label>
      <QueryView query={listings}>
        {(rows) => (
          <>
            <Card title="Ürün partileri">
              <ListingTable rows={rows.filter((l) => l.asset_type === "Harvest")} kind="Harvest" />
            </Card>
            <Card title="Ağaçlar">
              <ListingTable rows={rows.filter((l) => l.asset_type === "Tree")} kind="Tree" />
            </Card>
          </>
        )}
      </QueryView>
      <Card title="Son işlemler">
        <QueryView query={trades}>
          {(rows) =>
            rows.length === 0 ? (
              <Empty>Henüz işlem yok.</Empty>
            ) : (
              <TableScroll>
                <table className="table">
                  <thead>
                    <tr>
                      <th>İlan</th>
                      <th>Alıcı</th>
                      <th>Satıcı</th>
                      <th>Miktar</th>
                      <th>Tutar</th>
                      <th>Komisyon</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...rows].reverse().map((t) => (
                      <tr key={`${t.block_number}-${t.tx_hash}`}>
                        <td>#{t.listing_id}</td>
                        <td>
                          <Address value={t.buyer} you={address} />
                        </td>
                        <td>
                          <Address value={t.seller} you={address} />
                        </td>
                        <td>{t.amount === 1 ? "1" : <Kg grams={t.amount} />}</td>
                        <td>
                          <Sim wei={t.total_price} />
                        </td>
                        <td>
                          <Sim wei={t.fee} />
                        </td>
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
